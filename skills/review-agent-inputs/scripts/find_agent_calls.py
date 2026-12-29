#!/usr/bin/env python3
"""List the lines of a Python agent worth reading first in a security review."""

from __future__ import annotations

import argparse
import ast
import json
import sys
from collections.abc import Iterator
from pathlib import Path

SKIP_FOLDERS = {".git", ".venv", "venv", "node_modules", "__pycache__", "build", "dist"}

MODEL_CALLS = (
    "messages.create",
    "messages.stream",
    "messages.parse",
    "messages.tool_runner",
    "chat.completions.create",
    "responses.create",
    "generate_content",
)
CODE = {"eval", "exec", "compile", "os.system", "os.popen"}
LOADERS = {"pickle.load", "pickle.loads", "joblib.load", "torch.load", "yaml.load", "marshal.loads"}
SQL_METHODS = {"execute", "executemany", "executescript"}
HTTP = {
    f"{lib}.{verb}" for lib in ("requests", "httpx") for verb in ("get", "post", "put", "request")
}
HTTP |= {"urllib.request.urlopen", "urlopen"}
SENDERS = {"send_message", "sendmail", "send_email"}
FILES = {"open", "shutil.rmtree", "os.remove", "os.unlink", "shutil.move"}
KNOWN = CODE | LOADERS | HTTP | FILES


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


def inspect_call(node: ast.Call, imported: dict[str, str]) -> Iterator[tuple[str, str]]:
    name = called_name(node.func, imported)
    last = name.rpartition(".")[2]
    keywords = {k.arg: k.value for k in node.keywords if k.arg}
    first = node.args[0] if node.args else keywords.get("url") or keywords.get("args")

    if name.endswith(MODEL_CALLS):
        yield "model call", name
        if is_built(keywords.get("system")):
            yield "prompt", "system prompt is built from variables"
    if name in CODE and not is_fixed(first):
        yield "runs code", name
    if name.startswith("subprocess."):
        shell = keywords.get("shell")
        if shell is not None and not (isinstance(shell, ast.Constant) and not shell.value):
            yield "runs code", f"{name} with shell"
        elif not is_fixed(first):
            yield "runs code", f"{name} with a variable command"
    if name in LOADERS:
        yield "runs code", f"{name} can execute what it loads"
    if last in SQL_METHODS and is_built(first):
        yield "database", f"{name} with SQL built from strings"
    if name in HTTP and not is_fixed(first):
        yield "network", f"{name} with a variable address"
    if last in SENDERS:
        yield "sends", name
    if name in FILES and not is_fixed(first):
        mode = node.args[1] if len(node.args) > 1 else keywords.get("mode")
        writes = name != "open" or (
            isinstance(mode, ast.Constant) and any(c in str(mode.value) for c in "wax+")
        )
        if writes:
            yield "files", f"{name} changes a variable path"
    if last in {"write_text", "write_bytes", "unlink"} and isinstance(node.func, ast.Attribute):
        yield "files", f"{last} on a path"


def inspect_dict(node: ast.Dict) -> Iterator[tuple[str, str]]:
    pairs = {
        k.value: v
        for k, v in zip(node.keys, node.values, strict=True)
        if isinstance(k, ast.Constant)
    }
    kind = pairs.get("type")
    if isinstance(kind, ast.Constant) and kind.value == "tool_result":
        yield "tool result", "text the model reads next"
    role = pairs.get("role")
    if isinstance(role, ast.Constant) and role.value in ("system", "user", "developer"):
        built = pairs.get("content")
        if is_built(built):
            yield "prompt", f"{role.value} message is built from variables"


def scan_source(source: str) -> list[tuple[int, str, str]]:
    found = []
    tree = ast.parse(source)
    imported = imported_names(tree)
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            found += [(node.lineno, *hit) for hit in inspect_call(node, imported)]
        elif isinstance(node, ast.Dict):
            found += [(node.lineno, *hit) for hit in inspect_dict(node)]
    return sorted(set(found))


def python_files(root: Path) -> list[Path]:
    if root.is_file():
        return [root]
    return sorted(
        p for p in root.rglob("*.py") if not SKIP_FOLDERS & set(p.relative_to(root).parts)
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
            for line, kind, note in scan_source(path.read_text(encoding="utf-8-sig")):
                hits.append({"kind": kind, "file": path.as_posix(), "line": line, "note": note})
        except (SyntaxError, ValueError) as error:
            unreadable.append(f"{path.as_posix()}: {error}")
    if args.json:
        print(json.dumps({"files": len(files), "hits": hits, "unreadable": unreadable}, indent=2))
        return 0
    for kind in sorted({h["kind"] for h in hits}):
        print(kind)
        for h in (h for h in hits if h["kind"] == kind):
            print(f"  {h['file']}:{h['line']}  {h['note']}")
    for problem in unreadable:
        print(f"could not read {problem}")
    print(f"{len(files)} Python files, {len(hits)} places to read")
    return 0


if __name__ == "__main__":
    # Windows gives a pipe the local code page, which cannot hold every character.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
