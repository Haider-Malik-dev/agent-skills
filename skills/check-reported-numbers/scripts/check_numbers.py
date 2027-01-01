#!/usr/bin/env python3
"""Match the numbers in a text file to the result files they should come from."""

from __future__ import annotations

import argparse
import codecs
import csv
import glob
import json
import re
import sys
from collections.abc import Iterator
from pathlib import Path

# Decimals and percentages in any company: F1=0.99, ~12.5 ms, 7.5ms, .91, 0.81/0.79, 2.5e-5. Not as
# part of a name, version, date, id or path: GPT-4.1, 1.2.3, 24.12.2026, 0.1a2b, runs/0.5/.
MEASURE = re.compile(
    r"(?<![\w.#-])(?<![A-Za-z_.]/)"
    r"[-+\u2212]?(?:\d+(?:,\d{3})*(?:\.\d+)?|\.\d+)(?:[eE][-+]?\d{1,2})?"
    r"(?!\.?\d|[A-Za-z\u00b5\u03bc]*[\d_])\s?%?"
)
# Whole numbers are everywhere, so only those that stand alone.
WHOLE = re.compile(r"(?<![\w.,/#-])[-+\u2212]?\d+(?:,\d{3})*(?![\w-]|[.,]\d|\s?%)")
# The hyphen in 0.4-0.5, 7.5ms-9.5ms and 5-10% is no minus sign.
RANGE = re.compile(r"(\d(?:\s?%|(?![eE]-)[A-Za-z\u00b5\u03bc]{1,3})?)-(?=\d*\.\d|\d+\s?%)")
# ```json opens a code block, but ```0.91``` is code inside a line.
FENCE = re.compile(r"(`{3,}(?=[^`]*$)|~{3,})")
SKIP = [
    # Tags come first. In <td>0.91 the rest would look like the version requirement td>0.91, and the
    # address in <a href="https://example.com">0.91</a> would take the number along.
    re.compile(r"</?[a-z][a-z\d]*(?:\s[^<>]*=[^<>]*)?\s*/?>", re.I),
    re.compile(r"https?://\S+"),
    re.compile(r"\]\([^)]*\)"),  # link targets
    re.compile(r"<!--.*?-->"),
    re.compile(r"(?<!\w)_{1,3}(?=\S)|(?<=\S)_{1,3}(?!\w)"),  # _0.91_ in italics
    # Version requirements: numpy>=2.0 and ^18.2, but not F1 = 0.99 or recall >= 0.95.
    re.compile(r"(?:(?<=[\w\]])(?:[<>~!=]=|[<>])|\^)\d+(?:\.\d+)*(?!\s?%)"),
    re.compile(r"\b(?:python|version|v)\s?\d+(?:\.\d+)+", re.I),
]


def prose(text: str) -> Iterator[tuple[int, str]]:
    """The numbered lines outside code blocks and comments, by the rules of Markdown."""
    fence, comment = "", False
    for number, line in enumerate(text.splitlines(), 1):
        start = line.strip()
        if fence:  # ends with at least as many of the same character, and nothing else
            if len(start) >= len(fence) and set(start) == {fence[0]}:
                fence = ""
        elif comment or start.startswith("<!--"):
            comment = "-->" not in line
            if not comment:
                yield number, line.partition("-->")[2]
        elif opening := FENCE.match(start):
            fence = opening.group(1)
        else:
            yield number, line


def numbers_in_text(text: str, whole: bool = False) -> list[tuple[int, str]]:
    """(line, number) for each number outside code blocks, links and version strings."""
    found = []
    for number, line in prose(text):
        for pattern in SKIP:
            line = pattern.sub(" ", line)
        line = RANGE.sub(r"\1 to ", line)
        matches = [m for m in MEASURE.finditer(line) if re.search(r"[.%]|[eE]-", m.group())]
        if whole:
            matches = sorted([*matches, *WHOLE.finditer(line)], key=lambda m: m.start())
        found += [(number, m.group().strip()) for m in matches]
    return found


def _flatten(value: object, path: str):
    if isinstance(value, dict):
        for key, item in value.items():
            yield from _flatten(item, f"{path}.{key}" if path else str(key))
    elif isinstance(value, list):
        for i, item in enumerate(value):
            # A list of records is easier to follow by name than by position.
            label = item.get("name") or item.get("model") if isinstance(item, dict) else None
            yield from _flatten(item, f"{path}[{label or i}]")
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        yield path, float(value)


def read_text(path: Path) -> str:
    """UTF-8, or the UTF-16 that Windows PowerShell writes for ``python eval.py > scores.txt``."""
    data = path.read_bytes()
    utf16 = data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE))
    try:
        return data.decode("utf-16" if utf16 else "utf-8-sig")
    except UnicodeDecodeError as error:
        raise ValueError(f"{path} is not UTF-8 text") from error


def numbers_in_results(path: Path) -> list[tuple[str, float]]:
    """(where, value) for every number in a JSON, JSON lines, CSV or plain text file."""
    text = read_text(path)
    try:
        return _numbers(path, text)
    except json.JSONDecodeError as error:
        raise ValueError(f"{path} is not valid JSON: {error}") from error


def _numbers(path: Path, text: str) -> list[tuple[str, float]]:
    if path.suffix == ".json":
        return [(f"{path.name}: {where}", v) for where, v in _flatten(json.loads(text), "")]
    if path.suffix == ".jsonl":
        rows = [json.loads(line) for line in text.splitlines() if line.strip()]
        return [(f"{path.name}: {where}", v) for where, v in _flatten(rows, "")]
    if path.suffix == ".csv":
        out = []
        for i, row in enumerate(csv.DictReader(text.splitlines()), 2):
            for column, cell in row.items():
                try:
                    out.append((f"{path.name}: line {i}, {column}", float(cell)))
                except (TypeError, ValueError):
                    continue
        return out
    found = numbers_in_text(text.replace("```", ""), whole=True)
    return [(f"{path.name}: line {line}", _parse(token)[0]) for line, token in found]


def _parse(token: str) -> tuple[float, int, bool]:
    """Value, digits after the point, and whether it is a percentage."""
    percent = token.endswith("%")
    digits = token.rstrip("% ").replace(",", "").replace("\u2212", "-").lower()
    mantissa, _, exponent = digits.partition("e")
    places = len(mantissa.partition(".")[2]) - int(exponent or 0)
    return float(digits), places, percent


def find_source(token: str, results: list[tuple[str, float]]) -> str | None:
    """The first result that rounds to this number."""
    value, places, percent = _parse(token)
    slack = 0.5 * 10**-places + 1e-9
    for where, result in results:
        candidates = [result, result * 100] if percent else [result]
        if any(abs(c - value) <= slack for c in candidates):
            return where
    return None


def expand(patterns: list[str]) -> list[Path]:
    """The files behind each path. PowerShell and cmd pass wildcards on as they are."""
    paths: list[Path] = []
    for pattern in patterns:
        found = [pattern] if Path(pattern).exists() else sorted(glob.glob(pattern, recursive=True))
        if not found:
            raise FileNotFoundError(f"no file matches {pattern}")
        paths += map(Path, found)
    return paths


def known_values(tokens: list[str]) -> set[tuple[float, bool]]:
    """Value and whether it is a percentage, for each number given with --known."""
    values = set()
    for token in tokens:
        try:
            value, _, percent = _parse(token)
        except ValueError as error:
            raise ValueError(f"--known: {token} is not a number") from error
        values.add((value, percent))
    return values


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("document", type=Path)
    parser.add_argument("--results", nargs="+", required=True)
    parser.add_argument("--all", action="store_true", help="also check whole numbers")
    parser.add_argument(
        "--known",
        nargs="+",
        default=[],
        metavar="NUMBER",
        help="numbers that come from elsewhere, such as a price, and need no result",
    )
    args = parser.parse_args(argv)
    try:
        known = known_values(args.known)
        results = [entry for path in expand(args.results) for entry in numbers_in_results(path)]
        text = read_text(args.document)
    except (OSError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    missing = 0
    checked = numbers_in_text(text, args.all)
    for line, token in checked:
        source = find_source(token, results)
        if source is None and _parse(token)[::2] in known:
            source = "given with --known"
        missing += source is None
        print(f"{args.document.name}:{line}  {token:<10} {source or 'NO SOURCE'}")
    print(f"{len(checked)} numbers checked, {missing} without a source")
    return 1 if missing else 0


if __name__ == "__main__":
    # Windows gives a pipe the local code page, which cannot hold every character.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
