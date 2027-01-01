#!/usr/bin/env python3
"""List the lines of a Python agent or notebook worth reading first in a security review."""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from collections.abc import Iterator
from pathlib import Path

SKIP_FOLDERS = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", "build", "dist", ".ipynb_checkpoints",
}  # fmt: skip

MODEL_CALLS = (
    "messages.create",
    "messages.stream",
    "messages.parse",
    "messages.tool_runner",
    "messages.batches.create",
    "chat.completions.create",
    "chat.completions.parse",
    "chat.completions.stream",
    "responses.create",
    "responses.parse",
    "responses.stream",
    "generate_content",
    "generate_content_stream",
)
# client.messages.with_raw_response.create is the same call with the headers of the reply.
WRAPPERS = re.compile(r"\.with_(?:raw|streaming)_response\b")
CODE = {"eval", "exec", "compile", "os.system", "os.popen", "asyncio.create_subprocess_shell"}
COMMANDS = {
    "asyncio.create_subprocess_exec", "os.execv", "os.execve", "os.execvp", "os.execvpe",
    "os.startfile",
}  # fmt: skip
LOADERS = {"pickle.load", "pickle.loads", "joblib.load", "torch.load", "yaml.load", "marshal.loads"}
SQL_METHODS = {"execute", "executemany", "executescript"}
# SQLAlchemy: a statement put together by these keeps values apart from the SQL.
SQL_BUILDERS = {"select", "insert", "update", "delete", "union", "union_all"}
VERBS = {"get", "post", "put", "patch", "delete", "head", "options", "request", "stream"}
HTTP = {f"{lib}.{verb}" for lib in ("requests", "httpx") for verb in VERBS}
HTTP |= {"urllib.request.urlopen", "urlopen"}
HTTP_CLIENTS = {
    "requests.Session", "requests.session", "httpx.Client", "httpx.AsyncClient",
    "aiohttp.ClientSession",
}  # fmt: skip
SENDERS = {"send_message", "sendmail", "send_email"}
FILES = {
    "open", "os.remove", "os.unlink", "os.rename", "os.replace", "shutil.rmtree", "shutil.move",
    "shutil.copy", "shutil.copy2", "shutil.copyfile", "shutil.copytree",
}  # fmt: skip
# @beta_tool of Anthropic and @function_tool of OpenAI. Other libraries have a plain @tool.
TOOL_DECORATORS = {"beta_tool", "beta_async_tool", "function_tool"}
# Tools that a provider runs itself, such as web_search_20250305.
HOSTED_TOOL = re.compile(r"[a-z]+(?:_[a-z]+)*_20\d{6}")
KNOWN = CODE | COMMANDS | LOADERS | HTTP | HTTP_CLIENTS | FILES

# !pip install and %matplotlib, also as files = !ls. They are commands of the notebook, not Python.
NOTEBOOK_COMMAND = re.compile(r"^([ \t]*)(?:[\w, \t]+=[ \t]*)?[%!?].*$", re.M)
PYTHON_CELLS = {"%%time", "%%timeit", "%%capture"}

Values = dict[str, list[ast.expr | None]]


def dotted(node: ast.AST) -> str:
    """``client.messages.create`` for a chain of names, or as much of it as is readable."""
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{dotted(node.value)}.{node.attr}".lstrip(".")
    return ""


def imported_names(tree: ast.AST) -> dict[str, str]:
    """Full names behind ``import subprocess as sp`` and ``from os import system``."""
    names = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update((a.asname, a.name) for a in node.names if a.asname)
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            names.update((a.asname or a.name, f"{node.module}.{a.name}") for a in node.names)
    return names


def called_name(node: ast.AST, imported: dict[str, str]) -> str:
    """The name as written, or the full one when an import hides a call from the lists above."""
    name = dotted(node)
    head, dot, rest = name.partition(".")
    full = f"{imported.get(head, head)}{dot}{rest}"
    return full if full in KNOWN or full.startswith("subprocess.") else name


def http_clients(tree: ast.AST, imported: dict[str, str]) -> set[str]:
    """Names that hold an HTTP client: ``http`` or ``self.http`` after ``= httpx.Client()``."""
    names = set()
    for node in ast.walk(tree):
        targets: list[ast.AST | None] = []
        value: ast.AST | None = None
        if isinstance(node, ast.Assign):
            targets, value = list(node.targets), node.value
        elif isinstance(node, ast.NamedExpr):
            targets, value = [node.target], node.value
        elif isinstance(node, ast.withitem):
            targets, value = [node.optional_vars], node.context_expr
        elif isinstance(node, ast.AnnAssign):
            targets, value = [node.target], node.annotation
        elif isinstance(node, ast.arg):
            targets, value = [ast.Name(node.arg)], node.annotation
        if is_http_client(value, imported):
            names.update(dotted(target) for target in targets if target)
    return names - {""}


def is_http_client(node: ast.AST | None, imported: dict[str, str]) -> bool:
    """True for ``httpx.Client(...)``, and for ``httpx.Client`` as the type of an argument."""
    if isinstance(node, ast.BoolOp):  # http or httpx.Client()
        return any(is_http_client(part, imported) for part in node.values)
    if isinstance(node, ast.BinOp):  # httpx.Client | None
        return any(is_http_client(part, imported) for part in (node.left, node.right))
    if isinstance(node, ast.Call):
        node = node.func
    return node is not None and called_name(node, imported) in HTTP_CLIENTS


def is_fixed(node: ast.AST | None) -> bool:
    """True when the value is written in the source, so no outside text can be in it."""
    if node is None or isinstance(node, ast.Constant):
        return True
    if isinstance(node, (ast.List, ast.Tuple)):
        return all(is_fixed(item) for item in node.elts)
    return False


def is_built(node: ast.AST | None) -> bool:
    """True for a string put together from parts: f-string, +, % or .format()."""
    if isinstance(node, ast.JoinedStr):
        return any(isinstance(part, ast.FormattedValue) for part in node.values)
    if isinstance(node, ast.BinOp):
        return isinstance(node.op, (ast.Add, ast.Mod)) and not (
            is_fixed(node.left) and is_fixed(node.right)
        )
    return (
        isinstance(node, ast.Call)
        and isinstance(node.func, ast.Attribute)
        and node.func.attr == "format"
    )


def assigned_values(tree: ast.AST) -> Values:
    """What each name in the file can hold. None stands for a value that is not written there."""
    values: Values = {}
    read = set()

    def add(target: ast.expr, value: ast.expr) -> None:
        if isinstance(target, ast.Name):
            values.setdefault(target.id, []).append(value)
            read.add(target)

    for node in ast.walk(tree):
        if isinstance(node, ast.Assign):
            for target in node.targets:
                add(target, node.value)
        elif isinstance(node, (ast.AnnAssign, ast.NamedExpr)) and node.value:
            add(node.target, node.value)
        elif isinstance(node, ast.AugAssign):
            add(node.target, ast.BinOp(ast.Constant(""), node.op, node.value))
    for node in ast.walk(tree):
        if isinstance(node, ast.arg):
            values.setdefault(node.arg, []).append(None)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Store) and node not in read:
            values.setdefault(node.id, []).append(None)  # a loop, "with", or several at once
    return values


def possible(node: ast.expr, values: Values) -> Iterator[ast.expr]:
    """The expressions behind a name, or the name itself where that cannot be told."""
    todo, seen = [node], set()
    while todo:
        node = todo.pop()
        if isinstance(node, ast.IfExp):
            todo += [node.body, node.orelse]
        elif not isinstance(node, ast.Name) or None in values.get(node.id, [None]):
            yield node
        elif node.id not in seen:
            seen.add(node.id)
            todo += values[node.id]


def names_called(node: ast.expr) -> set[str]:
    """``{"select", "where"}`` for ``select(User).where(...)``."""
    names = set()
    while isinstance(node, (ast.Call, ast.Attribute)):
        if isinstance(node, ast.Call):
            node = node.func
            names.add(dotted(node).rpartition(".")[2])
        else:
            node = node.value
    return names


def sql_source(
    node: ast.expr | None, values: Values, seen: frozenset[ast.expr] = frozenset()
) -> str | None:
    """How outside text could get into the SQL, or None when it is written in the file."""
    found = set()
    for sql in possible(node, values) if node else ():
        called = names_called(sql)
        if sql in seen:  # sql = text(sql)
            continue
        if called == {"text"} and sql.args:  # SQLAlchemy again
            found.add(sql_source(sql.args[0], values, seen | {sql}))
        elif is_built(sql):
            found.add("built from strings")
        elif not is_fixed(sql) and not called & SQL_BUILDERS:
            found.add("from a variable")
    return min(found - {None}, default=None)


def is_built_text(content: ast.expr | None, values: Values) -> bool:
    """True when a prompt is put together from parts, as one string or as a list of blocks."""
    for item in possible(content, values) if content else ():
        blocks = item.elts if isinstance(item, ast.List) else []
        texts = [
            value
            for block in blocks
            if isinstance(block, ast.Dict)
            for key, value in zip(block.keys, block.values, strict=True)
            if isinstance(key, ast.Constant) and key.value == "text"
        ]
        if any(is_built(text) for part in [item, *texts] for text in possible(part, values)):
            return True
    return False


def is_request(node: ast.Call, imported: dict[str, str], clients: set[str]) -> bool:
    """True for ``httpx.get(...)`` and for the same call on a client or session."""
    if called_name(node.func, imported) in HTTP:
        return True
    if not isinstance(node.func, ast.Attribute) or node.func.attr not in VERBS:
        return False
    owner = node.func.value
    if isinstance(owner, ast.Call):  # httpx.Client().get(...)
        return is_http_client(owner, imported)
    return dotted(owner) in clients


def inspect_call(
    node: ast.Call, imported: dict[str, str], values: Values, clients: set[str]
) -> Iterator[tuple[str, str]]:
    func = node.func
    if isinstance(func, ast.Name):  # run = subprocess.run
        func = next((v for v in possible(func, values) if isinstance(v, ast.Attribute)), func)
    name = called_name(func, imported)
    last = name.rpartition(".")[2]
    keywords = {k.arg: k.value for k in node.keywords if k.arg}
    first = node.args[0] if node.args else keywords.get("url") or keywords.get("args")

    if WRAPPERS.sub("", name).endswith(MODEL_CALLS):
        yield "model call", name
        if is_built_text(keywords.get("system"), values):
            yield "prompt", "system prompt is built from variables"
    if name in CODE and not is_fixed(first):
        yield "runs code", name
    if name.startswith("subprocess."):
        shell = keywords.get("shell")
        if shell is not None and not (isinstance(shell, ast.Constant) and not shell.value):
            yield "runs code", f"{name} with shell"
        elif not is_fixed(first):
            yield "runs code", f"{name} with a variable command"
    if name in COMMANDS and not all(map(is_fixed, node.args)):
        yield "runs code", f"{name} with a variable command"
    if name in LOADERS:
        yield "runs code", f"{name} can execute what it loads"
    if last in SQL_METHODS and (source := sql_source(first, values)):
        yield "database", f"{name} with SQL {source}"
    if is_request(node, imported, clients):
        # request("GET", url) and stream("GET", url) take the address second.
        second = last in ("request", "stream")
        address = keywords.get("url") or next(iter(node.args[second:]), None)
        if not is_fixed(address):
            yield "network", f"{name} with a variable address"
    if last in SENDERS:
        yield "sends", name
    paths = [first] if name == "open" else [first, *node.args[1:2]]  # copy(source, target)
    if name in FILES and not all(map(is_fixed, paths)):
        mode = node.args[1] if len(node.args) > 1 else keywords.get("mode")
        writes = name != "open" or (
            isinstance(mode, ast.Constant) and any(c in str(mode.value) for c in "wax+")
        )
        if writes:
            yield "files", f"{name} changes a variable path"
    elif last == "open" and isinstance(func, ast.Attribute):  # path.open("w")
        mode = getattr(first or keywords.get("mode"), "value", None)
        if isinstance(mode, str) and re.fullmatch(r"[rbt]*[wax+][rwaxbt+]*", mode):
            yield "files", "open on a path"
    if last in {"write_text", "write_bytes", "unlink"} and isinstance(node.func, ast.Attribute):
        yield "files", f"{last} on a path"


def inspect_dict(node: ast.Dict, values: Values) -> Iterator[tuple[str, str]]:
    pairs = {
        k.value: v
        for k, v in zip(node.keys, node.values, strict=True)
        if isinstance(k, ast.Constant)
    }
    fixed = {k: v.value for k, v in pairs.items() if isinstance(v, ast.Constant)}
    kind, role = fixed.get("type"), fixed.get("role")
    # Anthropic, the OpenAI Responses API and OpenAI chat completions.
    if kind in ("tool_result", "function_call_output") or role == "tool":
        yield "tool result", "text the model reads next"
    if role in ("system", "user", "developer") and is_built_text(pairs.get("content"), values):
        yield "prompt", f"{role} message is built from variables"


def is_tool(decorator: ast.expr, imported: dict[str, str]) -> bool:
    """True for ``@mcp.tool()``, ``@agent.tool`` and the decorators of the model libraries."""
    if isinstance(decorator, ast.Call):
        decorator = decorator.func
    if isinstance(decorator, ast.Attribute):
        return decorator.attr in TOOL_DECORATORS | {"tool", "tool_plain"}
    original = imported.get(dotted(decorator), "").rpartition(".")[2]
    return original in TOOL_DECORATORS | {"tool"}


def described_tool(node: ast.Dict) -> str | None:
    """The name of a tool that is described to the model in a dict, or None for another dict."""
    pairs = {k.value: v for k, v in zip(node.keys, node.values, strict=True) if is_text(k)}
    kind, name = (v.value if is_text(v := pairs.get(key)) else "" for key in ("type", "name"))
    if HOSTED_TOOL.fullmatch(kind):
        return kind
    schema = pairs.get("parameters")
    # OpenAI puts the name and parameters next to the type, or in a dict of their own.
    is_schema = isinstance(schema, ast.Dict) and any(
        is_text(k) and k.value == "properties" for k in schema.keys
    )
    if "name" in pairs and (
        "input_schema" in pairs or is_schema or (schema and kind == "function")
    ):
        return name or "a tool with a variable name"
    return None


def is_text(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Constant) and isinstance(node.value, str)


def scan_source(source: str | bytes) -> list[tuple[int, str, str]]:
    found = []
    tree = ast.parse(source)
    imported, values = imported_names(tree), assigned_values(tree)
    clients = http_clients(tree, imported)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            found += [(node.lineno, *hit) for hit in inspect_call(node, imported, values, clients)]
        elif isinstance(node, ast.Dict):
            found += [(node.lineno, *hit) for hit in inspect_dict(node, values)]
            if tool := described_tool(node):
                found.append((node.lineno, "tool", tool))
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and any(
            is_tool(decorator, imported) for decorator in node.decorator_list
        ):
            found.append((node.lineno, "tool", f"{node.name}({ast.unparse(node.args)})"))
    return sorted(set(found))


def is_python(code: str) -> bool:
    try:
        ast.parse(code)
    except SyntaxError:
        return False
    return True


def notebook_source(text: str) -> tuple[str, list[tuple[int, int]], list[str]]:
    """The code of a notebook as one file, the (cell, line) of each line, and cells left out."""
    lines, places, unreadable = [], [], []
    for number, cell in enumerate(json.loads(text)["cells"], 1):
        if cell["cell_type"] != "code":
            continue
        code = "".join(cell["source"])  # a list of lines, or one string
        if code.lstrip().startswith("%%"):  # %%bash and %%html are not Python, %%time is
            magic, _, code = code.lstrip().partition("\n")
            if magic.split()[0] not in PYTHON_CELLS:
                continue
            code = f"pass\n{code}"
        try:
            if not is_python(code):  # only then, as a line of plain Python can start with % too
                code = NOTEBOOK_COMMAND.sub(r"\1pass", code)
                ast.parse(code)
        except SyntaxError as error:
            unreadable.append(f"cell {number}: {error}")
            continue
        for i, line in enumerate(code.split("\n"), 1):
            lines.append(line)
            places.append((number, i))
    return "\n".join(lines), places, unreadable


def scan_file(path: Path) -> tuple[list[dict], list[str]]:
    """The hits in one file, and what could not be read."""
    name = path.as_posix()
    if path.suffix != ".ipynb":
        # Bytes, because a Python file can name its own encoding in the first line.
        hits = scan_source(path.read_bytes())
        return [{"kind": k, "file": name, "line": n, "note": note} for n, k, note in hits], []
    try:
        source, places, unreadable = notebook_source(path.read_text(encoding="utf-8-sig"))
    except (KeyError, TypeError, AttributeError) as error:
        raise ValueError("not a notebook with cells") from error
    hits = []
    for number, kind, note in scan_source(source):
        cell, line = places[number - 1]
        hits.append({"kind": kind, "file": name, "cell": cell, "line": line, "note": note})
    return hits, [f"{name} {problem}" for problem in unreadable]


def python_files(root: Path) -> list[Path]:
    if root.is_file():
        return [root]
    return sorted(
        p
        for pattern in ("*.py", "*.ipynb")
        for p in root.rglob(pattern)
        if not SKIP_FOLDERS & set(p.relative_to(root).parts)
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if not args.path.exists():
        print(f"error: {args.path} not found", file=sys.stderr)
        return 2
    hits, unreadable = [], []
    files = python_files(args.path)
    for path in files:
        try:
            found, problems = scan_file(path)
        except RecursionError:
            unreadable.append(f"{path.as_posix()}: nested too deeply")
        except (OSError, SyntaxError, ValueError, MemoryError) as error:
            unreadable.append(f"{path.as_posix()}: {error}")
        else:
            hits += found
            unreadable += problems
    if args.json:
        print(json.dumps({"files": len(files), "hits": hits, "unreadable": unreadable}, indent=2))
        return 0
    for kind in sorted({h["kind"] for h in hits}):
        print(kind)
        for h in (h for h in hits if h["kind"] == kind):
            cell = f" cell {h['cell']}, line " if "cell" in h else ":"
            print(f"  {h['file']}{cell}{h['line']}  {h['note']}")
    for problem in unreadable:
        print(f"could not read {problem}")
    notebooks = sum(path.suffix == ".ipynb" for path in files)
    also = f" and {notebooks} notebooks" if notebooks else ""
    print(f"{len(files) - notebooks} Python files{also}, {len(hits)} places to read")
    return 0


if __name__ == "__main__":
    # Windows gives a pipe the local code page, which cannot hold every character.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
