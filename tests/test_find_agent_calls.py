import json

import pytest
from conftest import load_script

find = load_script("review-agent-inputs", "find_agent_calls")


@pytest.mark.parametrize(
    ("source", "kind"),
    [
        ("client.messages.create(model=m)", "model call"),
        ("client.messages.create(system=f'You help {name}')", "prompt"),
        ("{'role': 'user', 'content': 'Summarise: ' + mail}", "prompt"),
        ("{'type': 'tool_result', 'content': x}", "tool result"),
        ("eval(reply)", "runs code"),
        ("subprocess.run(cmd, shell=True)", "runs code"),
        ("subprocess.run([tool, arg])", "runs code"),
        ("joblib.load(path)", "runs code"),
        ("db.execute(f'SELECT * FROM {table}')", "database"),
        ("httpx.get(url)", "network"),
        ("open(path, 'w')", "files"),
        ("server.sendmail(a, b, c)", "sends"),
    ],
)
def test_places_worth_reading(source, kind):
    assert kind in {k for _, k, _ in find.scan_source(source)}


@pytest.mark.parametrize(
    ("source", "note"),
    [
        ("from subprocess import run\nrun(cmd, shell=True)", "subprocess.run with shell"),
        ("import subprocess as sp\nsp.run(cmd)", "subprocess.run with a variable command"),
        ("from os import system as sh\nsh(cmd)", "os.system"),
        ("from pickle import loads\nloads(data)", "pickle.loads can execute what it loads"),
        ("from requests import get\nget(url)", "requests.get with a variable address"),
        ("from shutil import rmtree\nrmtree(path)", "shutil.rmtree changes a variable path"),
        # Not in the lists under its full name, but still worth a look.
        ("from io import open\nopen(path, 'w')", "open changes a variable path"),
    ],
)
def test_calls_through_imported_names(source, note):
    assert [(line, n) for line, _, n in find.scan_source(source)] == [(2, note)]


@pytest.mark.parametrize(
    "source",
    [
        "{'role': 'user', 'content': 'Hello'}",
        "subprocess.run(['git', 'status'])",
        "subprocess.run(['git', 'status'], shell=False)",
        "db.execute('SELECT * FROM t WHERE id = ?', (x,))",
        "httpx.get('https://example.com')",
        "open(path)",
        "open(path, 'rb')",
        "from subprocess import run\nrun(['git', 'status'])",
        "from tasks import run, get\nrun(cmd)\nget(url)",
        "'eval(x)'",
    ],
)
def test_fixed_or_harmless_calls_are_left_out(source):
    assert find.scan_source(source) == []


@pytest.mark.parametrize(
    ("source", "hit"),
    [
        ("client.messages.with_raw_response.create(model=m)", "model call"),
        ("client.beta.messages.with_streaming_response.create(model=m)", "model call"),
        ("client.messages.batches.create(requests=batch)", "model call"),
        ("client.responses.parse(input=text)", "model call"),
        ("client.chat.completions.stream(messages=m)", "model call"),
        ("ask = client.messages.create\nask(model=m)", "model call"),
        ("asyncio.create_subprocess_shell(cmd)", "runs code"),
        ("asyncio.create_subprocess_exec(*command)", "runs code"),
        ("from asyncio import create_subprocess_shell as sh\nsh(cmd)", "runs code"),
        ("run = subprocess.run\nrun(cmd)", "runs code"),
        ("asyncio.create_subprocess_exec('git', 'clone', address)", "runs code"),
        ("os.execvp(tool, args)", "runs code"),
        ("os.replace(old, new)", "files"),
        ("shutil.copy('report.txt', target)", "files"),
        ("path.open('w')", "files"),
        ("Path(name).open(mode='ab')", "files"),
    ],
)
def test_calls_in_other_shapes(source, hit):
    assert [kind for _, kind, _ in find.scan_source(source)] == [hit]


@pytest.mark.parametrize(
    "source",
    [
        "asyncio.create_subprocess_shell('git status')",
        "asyncio.create_subprocess_exec('git', 'status')",
        "path.open()",
        "path.open('rb')",
        "archive.open('raw/members.txt')",
        "webbrowser.open('https://example.com')",
        "run = tasks.run\nrun(cmd)",
        "batches.create(name)",
    ],
)
def test_harmless_calls_in_other_shapes_are_left_out(source):
    assert find.scan_source(source) == []


@pytest.mark.parametrize(
    ("source", "name"),
    [
        ("http = httpx.Client()\nhttp.post(url, json=body)", "http.post"),
        ("async def f():\n async with httpx.AsyncClient() as c: await c.get(url)", "c.get"),
        ("with requests.Session() as s: s.delete(f'{base}/{id}')", "s.delete"),
        ("from aiohttp import ClientSession\nasync def f(s: ClientSession): s.get(url)", "s.get"),
        ("self.http = httpx.Client()\nself.http.stream('GET', url)", "self.http.stream"),
        ("self.http = http or httpx.Client()\nself.http.get(url)", "self.http.get"),
        ("def f(http: httpx.Client | None): http.get(url)", "http.get"),
        ("httpx.Client(timeout=5).get(url)", "get"),
        ("requests.patch(url)", "requests.patch"),
        ("requests.request('GET', url)", "requests.request"),
        ("httpx.stream('GET', url=url)", "httpx.stream"),
    ],
)
def test_requests_through_a_client_or_with_a_method(source, name):
    notes = [(kind, note) for _, kind, note in find.scan_source(source)]
    assert notes == [("network", f"{name} with a variable address")]


@pytest.mark.parametrize(
    "source",
    [
        "http = httpx.Client()\nhttp.get('https://example.com/rates')",
        "requests.request('GET', 'https://example.com')",
        "requests.request(method, 'https://example.com')",
        "http = httpx.Client()\nhttp.close()\nrow.get(key)",
        "from .web import Client\nhttp = Client()\nhttp.get(key)",
    ],
)
def test_fixed_addresses_and_other_objects_are_left_out(source):
    assert find.scan_source(source) == []


SQL_NOTES = {
    "built": "cur.execute with SQL built from strings",
    "variable": "cur.execute with SQL from a variable",
}


@pytest.mark.parametrize(
    ("source", "note"),
    [
        ("cur.execute(args['sql'])", "variable"),
        ("cur.execute(call.input.get('sql'))", "variable"),
        ("def run(sql):\n    cur.execute(sql)", "variable"),
        ("sql = reply.text\ncur.execute(sql)", "variable"),
        ("sql, limit = parse(reply)\ncur.execute(sql)", "variable"),
        ("cur.execute(text(sql))", "variable"),
        ("sql = reply.text\nsql = text(sql)\ncur.execute(sql)", "variable"),
        ("sql = f'SELECT * FROM {table}'\ncur.execute(sql)", "built"),
        ("sql = 'SELECT * FROM t'\nsql += ' WHERE ' + where\ncur.execute(sql)", "built"),
        ("base = 'SELECT ' + cols\nsql = base\ncur.execute(sql)", "built"),
    ],
)
def test_sql_that_is_not_written_in_the_call(source, note):
    assert [n for _, _, n in find.scan_source(source)] == [SQL_NOTES[note]]


@pytest.mark.parametrize(
    "source",
    [
        "SQL = 'SELECT 1'\ncur.execute(SQL)",
        "sql = 'SELECT 1'\nif paid:\n    sql = 'SELECT 2'\ncur.execute(sql, (x,))",
        "cur.execute(text('SELECT 1'))",
        "session.execute(select(User).where(User.id == x))",
        "a = b\nb = a\ncur.fetchone()",
        "sql = 'SELECT 1'\nsql = text(sql)\ncur.execute(sql)",
    ],
)
def test_sql_fixed_in_the_file_is_left_out(source):
    assert find.scan_source(source) == []


@pytest.mark.parametrize(
    ("source", "hit"),
    [
        ("{'role': 'tool', 'tool_call_id': i, 'content': x}", "tool result"),
        ("{'type': 'function_call_output', 'call_id': i, 'output': x}", "tool result"),
        ("{'role': 'user', 'content': [{'type': 'text', 'text': f'Read {mail}'}]}", "prompt"),
        ("ask = f'Read {mail}'\nm = {'role': 'user', 'content': ask}", "prompt"),
        ("ask = f'Read {mail}'\nm = {'role': 'user', 'content': [{'text': ask}]}", "prompt"),
        ("messages.create(system=[{'type': 'text', 'text': f'Help {name}'}])", "prompt"),
    ],
)
def test_tool_results_and_prompts_in_other_shapes(source, hit):
    assert {k for _, k, _ in find.scan_source(source)} - {"model call"} == {hit}


@pytest.mark.parametrize(
    ("source", "tool"),
    [
        ("@mcp.tool()\ndef read(box: str, n: int = 5) -> str: ...", "read(box: str, n: int=5)"),
        ("@mcp.tool(title='Read')\nasync def read(box): ...", "read(box)"),
        ("@agent.tool_plain\ndef read(box): ...", "read(box)"),
        ("from anthropic import beta_tool\n@beta_tool\ndef read(box): ...", "read(box)"),
        ("import anthropic\n@anthropic.beta_async_tool\nasync def read(box): ...", "read(box)"),
        ("from agents import function_tool as ft\n@ft\ndef read(box): ...", "read(box)"),
        ("from langchain_core.tools import tool\n@tool('r')\ndef read(box): ...", "read(box)"),
        ("t = {'name': 'read', 'description': d, 'input_schema': schema}", "read"),
        ("t = {'name': name, 'input_schema': {}}", "a tool with a variable name"),
        ("t = {'type': 'function', 'name': 'read', 'parameters': schema}", "read"),
        (
            "t = {'type': 'function', 'function': "
            "{'name': 'read', 'parameters': {'type': 'object', 'properties': {}}}}",
            "read",
        ),
        ("t = {'type': 'web_search_20250305', 'name': 'web_search'}", "web_search_20250305"),
    ],
)
def test_tools_the_model_is_offered(source, tool):
    assert [(k, n) for _, k, n in find.scan_source(source)] == [("tool", tool)]


@pytest.mark.parametrize(
    "source",
    [
        "@app.get('/')\ndef read(box): ...",
        "@tool\ndef read(box): ...",  # written in this file, so it can be anything
        "@cached\n@retry(3)\ndef read(box): ...",
        "run = {'name': 'baseline', 'parameters': {'lr': 0.1}}",
        "file = {'type': 'export_20250305.csv', 'name': 'export'}",
        "x = {**defaults, 'name': 'read', 1: 2}",
    ],
)
def test_other_functions_and_dicts_are_no_tools(source):
    assert find.scan_source(source) == []


def test_folder_scan(tmp_path, capsys):
    (tmp_path / "agent.py").write_text("x = 1\neval(reply)\n")
    (tmp_path / "broken.py").write_text("def (:\n")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "lib.py").write_text("eval(x)\n")
    assert find.main([str(tmp_path), "--json"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["files"] == 2
    assert [(h["line"], h["kind"]) for h in report["hits"]] == [(2, "runs code")]
    assert len(report["unreadable"]) == 1
    assert find.main([str(tmp_path / "missing")]) == 2


def cell(source, kind="code"):
    return {"cell_type": kind, "source": source, "metadata": {}}


def test_notebooks(tmp_path, capsys):
    cells = [
        cell("# eval(reply) is explained here", "markdown"),
        cell(["%pip install httpx\n", "import httpx\n", "http = httpx.Client()"]),
        cell("%%bash\nif true; then echo hi; fi"),
        cell("%%time\nfiles = !ls\nif files:\n    !echo {files}\nawait http.get(url)"),
        cell("print 'old'"),
        cell("eval(reply\n% values)"),
    ]
    path = tmp_path / "agent.ipynb"
    path.write_text(json.dumps({"cells": cells, "nbformat": 4}), encoding="utf-8")
    (tmp_path / "list.ipynb").write_text("[]")
    assert find.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "agent.ipynb cell 4, line 5  http.get with a variable address" in out
    assert "agent.ipynb cell 6, line 1  eval" in out
    assert "agent.ipynb cell 5: " in out
    assert "list.ipynb: not a notebook" in out
    assert out.endswith("0 Python files and 2 notebooks, 2 places to read\n")

    find.main([str(path), "--json"])
    hits = json.loads(capsys.readouterr().out)["hits"]
    assert [(h["cell"], h["line"]) for h in hits] == [(4, 5), (6, 1)]


def test_one_odd_file_does_not_stop_the_scan(tmp_path, capsys):
    (tmp_path / "a_deep.py").write_text("x = " + "+".join(["a"] * 30_000))
    latin = "# -*- coding: latin-1 -*-\nname = 'Jos\u00e9'\neval(reply)\n"
    (tmp_path / "b_latin.py").write_bytes(latin.encode("latin-1"))
    assert find.main([str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "b_latin.py:3  eval" in out
    assert "could not read" in out and "a_deep.py: " in out
