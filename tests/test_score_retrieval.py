import json
import math

import pytest
from conftest import load_script

score = load_script("score-retrieval", "score_retrieval")


def test_scores_by_hand():
    s = score.score_question({"a", "b"}, ["x", "a", "y", "b"], [1, 3, 5])
    assert (s["hit@1"], s["hit@3"], s["recall@3"], s["recall@5"]) == (0, 1, 0.5, 1)
    assert s["mrr@10"] == 0.5
    gain = 1 / math.log2(3) + 1 / math.log2(5)
    assert s["ndcg@10"] == pytest.approx(gain / (1 + 1 / math.log2(3)))


def test_repeated_results_count_once():
    repeated = score.score_question({"a"}, ["x", "x", "x", "a"], [2])
    assert repeated["hit@2"] == 1
    assert repeated["mrr@10"] == 0.5


def test_perfect_and_empty_runs():
    assert set(score.score_question({"a"}, ["a"], [1]).values()) == {1.0}
    assert set(score.score_question({"a"}, [], [1]).values()) == {0.0}


def write(path, rows):
    path.write_text("\n".join(json.dumps(r) for r in rows), encoding="utf-8")
    return str(path)


@pytest.fixture
def files(tmp_path):
    ids = [f"q{i}" for i in range(40)]
    questions = [{"id": q, "relevant": ["a"]} for q in ids] + [{"id": "none", "relevant": []}]
    good = [{"id": q, "results": ["a"]} for q in ids[:-1]]
    bad = [{"id": q, "results": ["x", "a"]} for q in ids]
    return {
        "questions": write(tmp_path / "questions.jsonl", questions),
        "good": write(tmp_path / "good.jsonl", good),
        "bad": write(tmp_path / "bad.jsonl", bad),
    }


def test_comparison(files, capsys):
    assert score.main([files["questions"], files["good"], "--baseline", files["bad"]]) == 0
    out = capsys.readouterr().out
    assert "40 questions" in out
    assert "1 without a relevant passage left out" in out
    assert "counted as misses: q39" in out
    assert "clear difference" in next(
        line for line in out.splitlines() if line.startswith("hit@1 ")
    )


def test_same_run_shows_no_difference(files, capsys):
    score.main([files["questions"], files["good"], "--baseline", files["good"], "--json"])
    report = json.loads(capsys.readouterr().out)
    assert report["scores"]["hit@1"] == {
        "score": 0.975,
        "baseline": 0.975,
        "difference_95pct": [0.0, 0.0],
        "questions_changed": 0,
    }
    assert report["misses"] == ["q39"]


@pytest.mark.parametrize(
    ("changed", "verdict"),
    [(1, "no clear difference"), (5, "only 5 changed, too few to tell"), (6, "clear difference")],
)
def test_a_few_questions_are_not_a_clear_difference(tmp_path, files, capsys, changed, verdict):
    # With five of forty the interval leaves out 0 already.
    old = [{"id": f"q{i}", "results": ["x" if i < changed else "a"]} for i in range(40)]
    new = [{"id": f"q{i}", "results": ["a"]} for i in range(40)]
    runs = write(tmp_path / "new.jsonl", new), write(tmp_path / "old.jsonl", old)
    score.main([files["questions"], runs[0], "--baseline", runs[1], "-k", "1"])
    hit = next(line for line in capsys.readouterr().out.splitlines() if line.startswith("hit@1 "))
    assert hit.endswith(f"   {verdict}")


def test_one_question_proves_nothing(tmp_path, capsys):
    questions = write(tmp_path / "q.jsonl", [{"id": "a", "relevant": ["p"]}])
    new = write(tmp_path / "new.jsonl", [{"id": "a", "results": ["p"]}])
    old = write(tmp_path / "old.jsonl", [{"id": "a", "results": ["x"]}])
    score.main([questions, new, "--baseline", old])
    assert "+1.000 to +1.000   only 1 changed, too few to tell" in capsys.readouterr().out


def test_questions_missing_from_the_baseline_are_named(tmp_path, files, capsys):
    half = [{"id": f"q{i}", "results": ["a"]} for i in range(20)]
    args = [files["questions"], files["good"], "--baseline", write(tmp_path / "half.jsonl", half)]
    assert score.main(args) == 0
    out = capsys.readouterr().out
    assert "1 not in the run, counted as misses: q39" in out
    assert "20 not in the baseline, counted as misses: q20, q21" in out
    score.main([*args, "--json"])
    report = json.loads(capsys.readouterr().out)
    assert report["not_in_run"] == ["q39"]
    assert report["not_in_baseline"] == [f"q{i}" for i in range(20, 40)]


@pytest.mark.parametrize("rows", [[{"id": "a"}], [{"id": "a", "relevant": ["x"]}] * 2])
def test_bad_question_files(tmp_path, files, rows, capsys):
    path = write(tmp_path / "broken.jsonl", rows)
    assert score.main([path, files["good"]]) == 2
    assert "line" in capsys.readouterr().err


@pytest.mark.parametrize("results", ["a", {"a": 0.9}, [{"id": "a", "score": 0.9}], None])
def test_results_must_be_a_list_of_ids(tmp_path, files, results, capsys):
    run = write(tmp_path / "run.jsonl", [{"id": "q0", "results": results}])
    assert score.main([files["questions"], run]) == 2
    assert "line 1: results must be a list of passage ids" in capsys.readouterr().err


def test_relevant_must_be_a_list_of_ids(tmp_path, files, capsys):
    questions = write(tmp_path / "text.jsonl", [{"id": "q0", "relevant": "a"}])
    assert score.main([questions, files["good"]]) == 2
    assert "line 1: relevant must be a list of passage ids" in capsys.readouterr().err


def test_numeric_ids_match_text_ids(tmp_path, capsys):
    questions = write(tmp_path / "q.jsonl", [{"id": 1, "relevant": [12]}])
    run = write(tmp_path / "r.jsonl", [{"id": "1", "results": ["12"]}])
    assert score.main([questions, run, "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["scores"]["hit@1"]["score"] == 1.0
