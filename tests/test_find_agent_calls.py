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
    "source",
    [
        "{'role': 'user', 'content': 'Hello'}",
        "subprocess.run(['git', 'status'])",
        "subprocess.run(['git', 'status'], shell=False)",
        "db.execute('SELECT * FROM t WHERE id = ?', (x,))",
        "httpx.get('https://example.com')",
        "open(path)",
        "open(path, 'rb')",
        "'eval(x)'",
    ],
)
def test_fixed_or_harmless_calls_are_left_out(source):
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
