"""The scripts are read through a pipe, which on Windows is not UTF-8 unless they ask for it."""

import json
import os
import subprocess
import sys

import pytest
from conftest import ROOT

NAME = "\u062f\u0639\u0648\u06cc"  # "claim" in Urdu, which no Western code page has


def run(script: str, *args: str) -> str:
    done = subprocess.run(
        [sys.executable, str(ROOT / "skills" / script), *args],
        capture_output=True,
        env={**os.environ, "PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"},
    )
    assert b"Traceback" not in done.stderr, done.stderr.decode()
    return done.stdout.decode("utf-8")


def test_check_numbers(tmp_path):
    (tmp_path / "README.md").write_text("Down by \u22120.35.", encoding="utf-8")
    (tmp_path / "r.json").write_text('{"change": -0.35}')
    script = "check-reported-numbers/scripts/check_numbers.py"
    out = run(script, str(tmp_path / "README.md"), "--results", str(tmp_path / "r.json"))
    assert "\u22120.35" in out


def test_score_retrieval(tmp_path):
    (tmp_path / "q.jsonl").write_text(json.dumps({"id": NAME, "relevant": ["a"]}))
    (tmp_path / "r.jsonl").write_text(json.dumps({"id": NAME, "results": ["b"]}))
    script = "score-retrieval/scripts/score_retrieval.py"
    assert f"top 10: {NAME}" in run(script, str(tmp_path / "q.jsonl"), str(tmp_path / "r.jsonl"))


@pytest.mark.parametrize(
    "script",
    [
        "review-agent-inputs/scripts/find_agent_calls.py",
        "check-fixtures-for-real-data/scripts/scan_fixtures.py",
    ],
)
def test_file_names(tmp_path, script):
    mail = "jo.bloggs@" + "somebank.co.uk"
    (tmp_path / f"{NAME}.py").write_text(f"eval(reply)  # {mail}\n")
    assert f"{NAME}.py:1" in run(script, str(tmp_path))
