#!/usr/bin/env python3
"""Find personal data that looks real in the text files of a repo. Output is masked."""

from __future__ import annotations

import argparse
import codecs
import re
import sys
from collections.abc import Iterator
from pathlib import Path

SKIP_FOLDERS = {
    ".git", ".venv", "venv", "node_modules", "__pycache__", "build", "dist",
    ".cache", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".hypothesis",
}  # fmt: skip
MAX_BYTES = 5_000_000

EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]+@((?:[\w-]+\.)+[A-Za-z]{2,})(?![\w@])")
CARD = re.compile(r"(?<![\w.-])\d(?:[ -]?\d){12,18}(?![\w-]|\.\d)")
# The same as it is printed on a card, for when an expiry date or other digits stand next to it.
CARD_LAYOUT = re.compile(
    r"(?<![\w.-])(?:\d{13,19}|\d{4}([ -])\d{4}\1\d{4}\1\d{4}|3\d{3}([ -])\d{6}\2\d{5})"
    r"(?![\w-]|\.\d)"
)
IBAN = re.compile(r"(?<!\w)[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,3})?(?!\w)")
SSN = re.compile(r"(?<![\w-])(\d{3})-(\d{2})-(\d{4})(?![\w-])")
PHONE = re.compile(
    r"(?<![\w.+-])(?:\+\d{1,3}[ .-]?(?:\(0?\d{1,4}\)|\d{1,4})(?:[ .-]?\d{2,4}){2,4}"
    r"|(?:\+?1[ .-])?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4})(?![\w-]|\.\d)"
)
# Numbers as people write them inside their own country, such as 07... and 020 ... in the UK and
# 03... and 042-... in Pakistan. Without a space or hyphen only mobiles, or every id would match.
NATIONAL = re.compile(
    r"(?<![\w.+/:-])(?:0[37]\d{9}|\(?0[1-9]\d{1,4}\)?[ -]\d{3,8}(?:[ -]\d{3,4}){0,2})"
    r"(?![\w-]|[.:/]\d)"
)
# With 00 for the plus sign, or without any sign as in a wa.me link. In one piece only mobiles of
# Pakistan and the UK, because an id can start with any digits.
UNSIGNED = re.compile(
    r"(?:(?<=wa\.me/)|(?<![\w.+/:-]))(?:(?:00)?(?:923|447)\d{9}"
    r"|00[1-9]\d{0,2}[ -]\(?\d{1,4}\)?(?:[ -]\d{2,8}){1,4})(?![\w-]|[.:/]\d)"
)
# What a web page or Word puts between digits: no-break spaces, and hyphens that are not "-".
TYPOGRAPHY = str.maketrans(
    dict.fromkeys("\u00a0\u2007\u2009\u202f", " ")
    | dict.fromkeys("\u2010\u2011\u2012\u2013\u2212", "-")
)

# Inside a JSON string a line break is written \n, which glues an "n" to the number that follows.
# Most libraries also write every letter and digit outside ASCII as a code, and some / as \/.
ESCAPE = re.compile(r"\\+(?:u([0-9a-fA-F]{4})|[nrt]|(/))")

RESERVED_DOMAINS = ("example.com", "example.net", "example.org", "example.jp")
RESERVED_ENDINGS = (".example", ".test", ".invalid", ".localhost")
NO_REPLY = re.compile(r"^(?:no-?reply|git)@|@users\.noreply\.github\.com$", re.I)
TEST_CARDS = {
    "4242424242424242", "4111111111111111", "4000056655665556", "5555555555554444",
    "5105105105105100", "2223003122003222", "378282246310005", "371449635398431",
    "6011111111111117", "6011000990139424", "3056930009020004", "3566002020360505",
    "4012888888881881", "4222222222222", "4000000000000002", "4000000000009995",
    "3530111333300000",
}  # fmt: skip
# One was printed on sample cards sold in wallets, the other is the usual placeholder.
VOID_SSNS = {"078-05-1120", "123-45-6789"}
# Ranges the UK regulator keeps free for film and television, without the leading 0.
UK_DRAMA = re.compile(
    r"7700900\d{3}|1632960\d{3}|2079460\d{3}|1(?:1[3-8]|[2-6]1)4960\d{3}|1914980\d{3}"
    r"|2920180\d{3}|3069990\d{3}|8081570\d{3}|9098790\d{3}"
)
# The examples printed in the IBAN registry and copied into most documentation.
EXAMPLE_IBANS = {
    "GB29NWBK60161331926819", "GB82WEST12345698765432", "DE89370400440532013000",
    "FR1420041010050500013M02606", "NL91ABNA0417164300", "ES9121000418450200051332",
    "CH9300762011623852957", "BE68539007547034", "IT60X0542811101000000123456",
    "PK36SCBL0000001123456702",
}  # fmt: skip


def luhn(digits: str) -> bool:
    total = 0
    for i, char in enumerate(reversed(digits)):
        value = int(char) * (2 if i % 2 else 1)
        total += value - 9 if value > 9 else value
    return total % 10 == 0


def iban_valid(iban: str) -> bool:
    moved = iban[4:] + iban[:4]
    return 15 <= len(iban) <= 34 and int("".join(str(int(c, 36)) for c in moved)) % 97 == 1


def reserved_phone(digits: str) -> bool:
    us = re.fullmatch(r"1?\d{3}(555)?(\d{3})?(01\d\d)", digits)
    if us and digits[-7:-4] == "555":
        return True
    return UK_DRAMA.fullmatch(re.sub(r"^(?:44)?0?", "", digits)) is not None


def plain(line: str) -> str:
    """The line as typed on an English keyboard: digits of any alphabet, spaces and hyphens."""
    line = ESCAPE.sub(lambda m: chr(int(m[1], 16)) if m[1] else m[2] or " ", line)
    line = line.translate(TYPOGRAPHY)
    return "".join(str(int(c)) if c.isdecimal() else c for c in line)


def scan_line(line: str) -> Iterator[tuple[str, str]]:
    """(kind, value) for each value that could belong to a person."""
    line = plain(line)
    taken: list[tuple[int, int]] = []

    def free(match: re.Match[str]) -> bool:
        return all(match.end() <= a or match.start() >= b for a, b in taken)

    for match in EMAIL.finditer(line):
        taken.append(match.span())
        domain = match.group(1).lower()
        fake = domain.endswith(RESERVED_ENDINGS) or any(
            domain == d or domain.endswith(f".{d}") for d in RESERVED_DOMAINS
        )
        if not fake and not NO_REPLY.search(match.group()):
            yield "email", match.group()
    for match in IBAN.finditer(line):
        value = match.group().replace(" ", "")
        if iban_valid(value):
            taken.append(match.span())
            if value not in EXAMPLE_IBANS:
                yield "iban", value
    for match in (*CARD.finditer(line), *CARD_LAYOUT.finditer(line)):
        digits = re.sub(r"\D", "", match.group())
        if free(match) and digits[0] in "23456" and len(set(digits)) > 2 and luhn(digits):
            taken.append(match.span())
            if digits not in TEST_CARDS:
                yield "card", digits
    for match in SSN.finditer(line):
        area, group, serial = match.groups()
        if free(match):
            taken.append(match.span())
            issued = area not in ("000", "666") and area < "900" and group != "00"
            if issued and serial != "0000" and match.group() not in VOID_SSNS:
                yield "ssn", match.group()
    for match in (*PHONE.finditer(line), *UNSIGNED.finditer(line)):
        digits = re.sub(r"\D", "", match.group()).removeprefix("00")
        if free(match) and 10 <= len(digits) <= 15 and not reserved_phone(digits):
            taken.append(match.span())
            yield "phone", match.group()
    for match in NATIONAL.finditer(line):
        digits = re.sub(r"\D", "", match.group())
        if free(match) and 10 <= len(digits) <= 11 and not reserved_phone(digits):
            yield "phone", match.group()


def mask(kind: str, value: str) -> str:
    if kind == "email":
        name, _, domain = value.partition("@")
        return f"{name[0]}***@{domain}"
    kept = 0
    out = []
    for char in reversed(value):
        if char.isalnum():
            kept += 1
            out.append(char if kept <= 2 else "*")
        else:
            out.append(char)
    return "".join(reversed(out))


def read_text(path: Path) -> str:
    """UTF-8, or what a CSV from Excel and a file from Windows PowerShell are often saved in."""
    data = path.read_bytes()
    if data.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
        return data.decode("utf-16")
    if b"\0" in data:
        raise ValueError("binary")
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return data.decode("cp1252", errors="replace")


def text_files(root: Path) -> Iterator[Path]:
    if root.is_file():
        yield root
        return
    for path in sorted(root.rglob("*")):
        if path.is_file() and not SKIP_FOLDERS & set(path.relative_to(root).parts):
            yield path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path, nargs="?", default=Path("."))
    args = parser.parse_args(argv)
    if not args.path.exists():
        print(f"error: {args.path} not found", file=sys.stderr)
        return 2
    scanned, skipped, hits = 0, [], 0
    for path in text_files(args.path):
        try:
            if path.stat().st_size > MAX_BYTES:
                raise ValueError("too large")
            text = read_text(path)
        except (OSError, ValueError):
            skipped.append(path.as_posix())
            continue
        scanned += 1
        for number, line in enumerate(text.splitlines(), 1):
            for kind, value in scan_line(line):
                hits += 1
                print(f"{path.as_posix()}:{number}  {kind:<6} {mask(kind, value)}")
    print(f"{scanned} text files scanned, {hits} values to check")
    if skipped:
        print(f"{len(skipped)} binary or large files not scanned: {', '.join(skipped[:10])}")
    return 1 if hits else 0


if __name__ == "__main__":
    # Windows gives a pipe the local code page, which cannot hold every character.
    sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(main())
