#!/usr/bin/env python3
"""Score ranked search results against labelled questions."""

from __future__ import annotations

import argparse
import json
import math
import random
import sys
from pathlib import Path


def read_jsonl(path: Path, field: str) -> dict[str, list[str]]:
    rows: dict[str, list[str]] = {}
    for number, line in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
            key, values = str(row["id"]), row[field]
        except (json.JSONDecodeError, KeyError, TypeError) as error:
            raise ValueError(f"{path.name} line {number}: needs id and {field}") from error
        # A single string would be read letter by letter and score as a plain miss.
        if not isinstance(values, list) or not all(isinstance(v, (str, int)) for v in values):
            raise ValueError(f"{path.name} line {number}: {field} must be a list of passage ids")
        if key in rows:
            raise ValueError(f"{path.name} line {number}: id {key} appears twice")
        rows[key] = [str(v) for v in values]
    return rows


def score_question(relevant: set[str], ranked: list[str], ks: list[int]) -> dict[str, float]:
    ranked = list(dict.fromkeys(ranked))  # several chunks of one page count once
    scores: dict[str, float] = {}
    for k in ks:
        found = len(relevant & set(ranked[:k]))
        scores[f"hit@{k}"] = float(found > 0)
        scores[f"recall@{k}"] = found / len(relevant)
    top = ranked[:10]
    scores["mrr@10"] = next((1 / i for i, d in enumerate(top, 1) if d in relevant), 0.0)
    gain = sum(1 / math.log2(i + 1) for i, d in enumerate(top, 1) if d in relevant)
    ideal = sum(1 / math.log2(i + 1) for i in range(1, min(len(relevant), 10) + 1))
    scores["ndcg@10"] = gain / ideal
    return scores


def score_run(
    questions: dict[str, list[str]], run: dict[str, list[str]], ks: list[int]
) -> dict[str, dict[str, float]]:
    """Scores per question. A question the run skipped counts as a miss."""
    return {q: score_question(set(rel), run.get(q, []), ks) for q, rel in questions.items()}


# By chance alone, five questions that change all go the same way once in 16 times. With six it is
# once in 32, which is below the usual 5%.
ENOUGH_CHANGED = 6


def verdict(entry: dict) -> str:
    low, high = entry["difference_95pct"]
    if low <= 0 <= high:
        return "no clear difference"
    if entry["questions_changed"] < ENOUGH_CHANGED:
        return f"only {entry['questions_changed']} changed, too few to tell"
    return "clear difference"


def interval(differences: list[float], rounds: int = 2000, seed: int = 0) -> tuple[float, float]:
    """95% bootstrap interval for the mean difference, resampling questions."""
    rng = random.Random(seed)
    n = len(differences)
    means = sorted(sum(rng.choices(differences, k=n)) / n for _ in range(rounds))
    return means[int(0.025 * rounds)], means[int(0.975 * rounds) - 1]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("questions", type=Path, help='lines of {"id", "relevant"}')
    parser.add_argument("run", type=Path, help='lines of {"id", "results"}, best result first')
    parser.add_argument("--baseline", type=Path, help="a second run to compare with")
    parser.add_argument("-k", default="1,5,10", help="cut-offs, default 1,5,10")
    parser.add_argument("--json", action="store_true", help="print the scores as JSON")
    args = parser.parse_args(argv)
    try:
        ks = sorted({int(k) for k in args.k.split(",")})
        if ks[0] < 1:
            raise ValueError("-k needs positive numbers")
        labelled = read_jsonl(args.questions, "relevant")
        questions = {q: rel for q, rel in labelled.items() if rel}
        if not questions:
            raise ValueError(f"{args.questions.name} has no question with a relevant passage")
        run = read_jsonl(args.run, "results")
        baseline = read_jsonl(args.baseline, "results") if args.baseline else None
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2

    ours = score_run(questions, run, ks)
    theirs = score_run(questions, baseline, ks) if baseline is not None else None
    report = {}
    for name in next(iter(ours.values())):
        entry = {"score": round(sum(s[name] for s in ours.values()) / len(ours), 4)}
        if theirs:
            entry["baseline"] = round(sum(s[name] for s in theirs.values()) / len(theirs), 4)
            differences = [ours[q][name] - theirs[q][name] for q in questions]
            low, high = interval(differences)
            entry["difference_95pct"] = [round(low, 4), round(high, 4)]
            entry["questions_changed"] = sum(d != 0 for d in differences)
        report[name] = entry
    misses = [q for q, s in ours.items() if s["mrr@10"] == 0]
    absent = {"run": [q for q in questions if q not in run]}
    if baseline is not None:
        absent["baseline"] = [q for q in questions if q not in baseline]

    if args.json:
        body = {"questions": len(questions), "scores": report, "misses": misses}
        print(json.dumps({**body, **{f"not_in_{name}": ids for name, ids in absent.items()}}))
        return 0
    print(f"{len(questions)} questions")
    if skipped := len(labelled) - len(questions):
        print(f"{skipped} without a relevant passage left out")
    for name, ids in absent.items():
        if ids:
            print(f"{len(ids)} not in the {name}, counted as misses: {', '.join(ids[:10])}")
    for name, entry in report.items():
        line = f"{name:<11}{entry['score']:.3f}"
        if theirs:
            low, high = entry["difference_95pct"]
            line += f"   baseline {entry['baseline']:.3f}   {low:+.3f} to {high:+.3f}"
            line += f"   {verdict(entry)}"
        print(line)
    if misses:
        print(f"nothing relevant in the top 10: {', '.join(misses[:20])}")
    return 0


if __name__ == "__main__":
    # Windows gives a pipe the local code page, which cannot hold every character.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
