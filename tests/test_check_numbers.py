import json

import pytest
from conftest import load_script

check = load_script("check-reported-numbers", "check_numbers")


def test_reads_numbers_but_not_versions_links_or_code():
    text = """Accuracy is 91.0% and F1 0.8889, up from 0.85.
Needs Python 3.12 and numpy>=2.0. See [paper](https://x.example/1.5) or https://x.example/2.5.
```
0.123
```
| bm25 | 0.933 | 1,234.5 ms |
"""
    assert check.numbers_in_text(text) == [
        (1, "91.0%"),
        (1, "0.8889"),
        (1, "0.85"),
        (6, "0.933"),
        (6, "1,234.5"),
    ]


@pytest.mark.parametrize(
    ("text", "numbers"),
    [
        ("F1 = 0.99, accuracy=99.9%, recall >= 0.95", ["0.99", "99.9%", "0.95"]),
        ("~12.5 ms, <0.001, p95 of 7.5ms, 3.5x faster", ["12.5", "0.001", "7.5", "3.5"]),
        ("0.4-0.5, 7.5ms-9.5ms, 40%-50%, 5-10%", ["0.4", "0.5", "7.5", "9.5", "40%", "50%", "10%"]),
        ("a 2.5-point lead", ["2.5"]),
        ("precision .91, change -.02", [".91", "-.02"]),
        ("0.81/0.79 and 0.91,0.92", ["0.81", "0.79", "0.91", "0.92"]),
        ("learning rate 2.5e-5, then 1e-6", ["2.5e-5", "1e-6"]),
    ],
)
def test_numbers_are_read_however_they_are_written(text, numbers):
    assert [n for _, n in check.numbers_in_text(text)] == numbers


@pytest.mark.parametrize(
    "text",
    [
        "numpy>=2.0, torch==2.5.1, typer[all]>=0.15, pandas<3.0 and ^18.2",
        "GPT-4.1, claude-3.5, qwen2.5 and v1.2.3",
        "2026-12-24, 24.12.2026, 10.0.0.1, 1,234 rows and reports/0.5/a.txt",
        "commits 0.1a2b, 1234e56 and 12e4567",
    ],
)
def test_versions_names_and_dates_are_left_out(text):
    assert check.numbers_in_text(text) == []


@pytest.mark.parametrize(
    "block",
    [
        "```\n0.1\n```",
        "~~~\n0.1\n```\n0.2\n~~~",  # shows how to write a code block
        "````markdown\n```\n0.1\n```\n````",
        "```console\n$ run\n```json\n0.1\n```",
        "  ```\n  0.1\n  ```  ",
        "<!-- old table\n0.1\n-->",
        "<!-- 0.1 -->",
    ],
)
def test_text_after_a_code_block_or_comment_is_read(block):
    text = f"F1 0.91\n{block}\nrecall 0.77\n"
    assert [n for _, n in check.numbers_in_text(text)] == ["0.91", "0.77"]


def test_three_backticks_inside_a_line_open_no_block():
    text = "```--fast``` gives 0.91\nand 0.77 <!-- was 0.75 --> without\n"
    assert check.numbers_in_text(text) == [(1, "0.91"), (2, "0.77")]


def test_whole_numbers_are_optional():
    assert check.numbers_in_text("caught 44 of 60") == []
    assert check.numbers_in_text("caught 44 of 60", whole=True) == [(1, "44"), (1, "60")]


@pytest.mark.parametrize(
    ("token", "found"),
    [
        ("0.909", True),
        ("0.91", True),
        ("90.9%", True),
        ("91%", True),
        ("0.908", False),
        ("90.8%", False),
        ("0.9089", False),
        (".91", True),
        (".92", False),
        ("9.1e-1", True),
        ("9.2e-1", False),
        ("90.88", False),
    ],
)
def test_matching_allows_rounding_but_not_drift(token, found):
    assert (check.find_source(token, [("a", 0.90877)]) is not None) == found


def test_rounding_uses_the_digits_shown():
    assert check.find_source("0.9088", [("a", 0.90877)]) == "a"
    assert check.find_source("0.9089", [("a", 0.90877)]) is None


def test_result_formats(tmp_path):
    (tmp_path / "a.json").write_text(json.dumps({"models": [{"model": "glm", "gini": 0.28}]}))
    (tmp_path / "b.csv").write_text("name,score\nx,0.5\n")
    (tmp_path / "c.jsonl").write_text('{"f1": 0.7}\n')
    (tmp_path / "d.txt").write_text("p95 12.5 ms\n")
    found = [
        e for n in ("a.json", "b.csv", "c.jsonl") for e in check.numbers_in_results(tmp_path / n)
    ]
    assert found == [
        ("a.json: models[glm].gini", 0.28),
        ("b.csv: line 2, score", 0.5),
        ("c.jsonl: [0].f1", 0.7),
    ]
    assert ("d.txt: line 1", 12.5) in check.numbers_in_results(tmp_path / "d.txt")


@pytest.mark.parametrize(
    ("text", "numbers"),
    [
        ("<tr><td>small</td><td>0.91</td><TD align='right'>88.5%</TD></tr>", ["0.91", "88.5%"]),
        ("<b>0.91</b><br/>0.92 <sub>\u00b10.02</sub>", ["0.91", "0.92", "0.02"]),
        ("F1 rose to _0.91_, then to __0.93__ (_was 0.88_).", ["0.91", "0.93", "0.88"]),
        ('<a href="https://example.com/runs/0.5">0.91</a>, <https://example.com/0.7>', ["0.91"]),
        ('<img src="f1.svg" width="62.5%"> <col style="width: 12.5%">', []),
        ("numpy>=2.0, torch>2.1 and run_0.5_final", []),
        ("recall > 0.95 and latency < 12.5 ms", ["0.95", "12.5"]),
    ],
)
def test_numbers_between_tags_and_underscores(text, numbers):
    assert [n for _, n in check.numbers_in_text(text)] == numbers


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "utf-16"])
def test_files_written_by_windows_powershell(tmp_path, capsys, encoding):
    readme, log = tmp_path / "README.md", tmp_path / "scores.txt"
    readme.write_text("It scores 0.912.\n", encoding=encoding)
    log.write_text("accuracy 0.9118\n", encoding=encoding)
    assert check.main([str(readme), "--results", str(log)]) == 0
    assert "scores.txt: line 1" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("name", "data", "problem"),
    [
        ("scores.json", b"{'f1': 0.9}", "is not valid JSON: Expecting"),
        ("scores.jsonl", b'{"f1": 0.9}\n{"f1": ', "is not valid JSON: Expecting"),
        ("scores.txt", b"Genauigkeit f\xfcr Deutsch: 0.9", "is not UTF-8 text"),
    ],
)
def test_a_file_that_cannot_be_read_is_named(tmp_path, capsys, name, data, problem):
    (tmp_path / "README.md").write_text("It scores 0.9.\n")
    (tmp_path / "good.json").write_text("{}")
    (tmp_path / name).write_bytes(data)
    results = [str(tmp_path / "good.json"), str(tmp_path / name)]
    assert check.main([str(tmp_path / "README.md"), "--results", *results]) == 2
    assert f"{name} {problem}" in capsys.readouterr().err


def test_exit_codes(tmp_path, capsys):
    results = tmp_path / "r.json"
    results.write_text('{"f1": 0.8462}')
    readme = tmp_path / "README.md"
    readme.write_text("F1 is 0.846.")
    assert check.main([str(readme), "--results", str(results)]) == 0
    assert "r.json: f1" in capsys.readouterr().out
    readme.write_text("F1 is 0.864.")
    assert check.main([str(readme), "--results", str(results)]) == 1
    assert "NO SOURCE" in capsys.readouterr().out
    assert check.main([str(readme), "--results", str(tmp_path / "none.json")]) == 2


def test_wildcards_the_shell_did_not_expand(tmp_path, capsys):
    (tmp_path / "runs" / "a").mkdir(parents=True)
    (tmp_path / "runs" / "a" / "m.json").write_text('{"f1": 0.8462}')
    (tmp_path / "[old].json").write_text('{"f1": 0.71}')  # a name, not a pattern
    readme = tmp_path / "README.md"
    readme.write_text("F1 is 0.846, before 0.71.")
    patterns = [str(tmp_path / "*" / "a" / "*.json"), str(tmp_path / "[old].json")]
    assert check.main([str(readme), "--results", *patterns]) == 0
    assert check.main([str(readme), "--results", str(tmp_path / "*.csv")]) == 2
    assert "no file matches" in capsys.readouterr().err


def test_numbers_from_elsewhere_can_be_accepted(tmp_path, capsys):
    (tmp_path / "r.json").write_text('{"f1": 0.8462}')
    readme = tmp_path / "README.md"
    readme.write_text("F1 is 0.846. A call costs $0.25, or 1,234.50 a day, 5.0% off. Change -0.3.")
    args = [str(readme), "--results", str(tmp_path / "r.json"), "--known"]
    assert check.main([*args, "0.25", "1234.5", "5%", "-0.3"]) == 0
    out = capsys.readouterr().out
    assert "README.md:1  0.25       given with --known" in out
    assert "5 numbers checked, 0 without a source" in out
    assert check.main([*args, "0.25", "1234.5", "5", "-0.3"]) == 1  # 5 is not 5%
    assert "5.0%       NO SOURCE" in capsys.readouterr().out
    assert check.main([*args, "price"]) == 2
    assert "price is not a number" in capsys.readouterr().err
