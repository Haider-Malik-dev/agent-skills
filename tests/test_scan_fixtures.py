import json

import pytest
from conftest import load_script

scan = load_script("check-fixtures-for-real-data", "scan_fixtures")


def make_card(prefix: str) -> str:
    """A number that passes the checksum, built here so that none is written in the repo."""
    return next(prefix + str(d) for d in range(10) if scan.luhn(prefix + str(d)))


def make_iban(country: str, account: str) -> str:
    return next(
        iban for check in range(2, 99) if scan.iban_valid(iban := f"{country}{check:02}{account}")
    )


CASES = [
    ("email", "jo.bloggs@" + "somebank.co.uk"),
    ("card", make_card("453201511283036")),
    ("iban", make_iban("GB", "ABCD10203012345678")),
    ("ssn", "-".join(["219", "09", "9999"])),
    ("phone", "+44 " + "7911 123456"),
    ("phone", "(212) " + "736-5000"),
    ("phone", "07911 " + "123456"),
    ("phone", "07911" + "123456"),
    ("phone", "020 7123 " + "4567"),
    ("phone", "(0161) 234 " + "5678"),
    ("phone", "0300-" + "1234567"),  # Pakistan, a mobile and a landline
    ("phone", "042-" + "31234567"),
]


@pytest.mark.parametrize(("kind", "value"), CASES)
def test_real_looking_values(kind, value):
    assert [k for k, _ in scan.scan_line(f"contact: {value}, thanks")] == [kind]


@pytest.mark.parametrize(
    "written",
    [
        "".join(chr(0x06F0 + int(d)) for d in "0300" + "1234567"),  # Urdu digits
        "+" + "".join(chr(0x0660 + int(d)) for d in "92300" + "1234567"),  # Arabic digits
        "0300\u2011" + "1234567",  # the hyphen of Word that does not break
        "+92\u00a0300\u00a0" + "1234567",
        "0092 300 " + "1234567",
        "0092300" + "1234567",
        "https://wa.me/92300" + "1234567",
        "0044 7911 " + "123456",
        "0049 30 " + "12345678",
    ],
)
def test_phone_numbers_in_other_writing(written):
    assert [k for k, _ in scan.scan_line(f"call {written}, thanks")] == ["phone"]


@pytest.mark.parametrize(("kind", "value"), CASES)
def test_values_inside_a_json_string(kind, value):
    text = json.dumps(f"Hello,\n{value}\n\tthanks")
    assert [k for k, _ in scan.scan_line(text)] == [kind]
    assert [k for k, _ in scan.scan_line(json.dumps({"raw": text}))] == [kind]


@pytest.mark.parametrize("gap", ["\u00a0", "\u2009"])
def test_characters_that_json_writes_as_a_code(gap):
    digits = "".join(chr(0x06F0 + int(d)) for d in "0300" + "1234567")
    for number in (digits, f"0300{gap}" + "1234567"):
        line = json.dumps(f"call {number}")
        assert line.isascii()
        assert [k for k, _ in scan.scan_line(line)] == ["phone"]
    assert [k for k, _ in scan.scan_line(r"https:\/\/wa.me\/92300" + "1234567")] == ["phone"]


@pytest.mark.parametrize(
    "layout",
    [
        "{card} 12/27",
        "{grouped} 12/27 123",
        "{grouped} 12 27",
        "{dashed} 12-27",
        "12/27 {grouped}",
        "17 {grouped}",
        "{card},12/27,123",
    ],
)
def test_cards_next_to_an_expiry_date(layout):
    card = CASES[1][1]
    groups = [card[i : i + 4] for i in range(0, 16, 4)]
    line = layout.format(card=card, grouped=" ".join(groups), dashed="-".join(groups))
    assert list(scan.scan_line(line)) == [("card", card)]


@pytest.mark.parametrize(
    "line",
    [
        "a@example.com b@mail.example.org c@shop.test d@x.invalid",
        "noreply@github.com 1+user@users.noreply.github.com",
        "git@github.com:owner/repo.git",
        "card 4242 4242 4242 4242 and 4111111111111111",
        "iban GB82 WEST 1234 5698 7654 32",
        "ssn 000-12-3456 or 666-12-3456 or 900-12-3456",
        "ssn 078-05-1120 or 123-45-6789",
        "call +44 (0)20 7946 0123 or 0161 496 0999 or 01632 960001",
        "call (212) 555-0123 or 07700 900123 or +44 7700 900123",
        "commit 9f86d081884c7d659a2feaa0c55ad015",
        "2026-12-24 03:57:26, 1798084156, 0.6225812345678",
        "id 1234567890123456",
        "4242 4242 4242 4242 12/27 123",
        "call 0044 7700 900123 or 001 212 555 0123 or 447700900123",
        "part 0012 345 678, id 001234567890, file /img/923001234567.png",
        "0306 999 0123, 0808 157 0123, 0909 879 0123 and 029 2018 0123",
        "01-12-2026 03:57:26, order 0123456789, row 00012345678, 0123 4567 8901 2345",
    ],
)
def test_reserved_and_unrelated_values(line):
    assert list(scan.scan_line(line)) == []


@pytest.mark.parametrize(("kind", "value"), CASES)
def test_values_are_masked(kind, value):
    masked = scan.mask(kind, value)
    assert masked != value
    assert masked.count("*") >= 3


def test_folder_scan(tmp_path, capsys):
    (tmp_path / "seed.sql").write_text(f"x\n{CASES[0][1]}\n")
    (tmp_path / "logo.png").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "node_modules" / "a.txt").write_text(CASES[0][1])
    assert scan.main([str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "seed.sql:2  email" in out
    assert CASES[0][1] not in out
    assert "1 text files scanned, 1 values to check" in out
    assert "logo.png" in out
    (tmp_path / "seed.sql").write_text("a@example.com")
    assert scan.main([str(tmp_path)]) == 0


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1252", "utf-16"])
def test_text_is_scanned_in_other_encodings(tmp_path, capsys, encoding):
    text = f"name,email\r\nZoë,{CASES[0][1]}\r\n"
    (tmp_path / "customers.csv").write_bytes(text.encode(encoding))
    assert scan.main([str(tmp_path)]) == 1
    assert "customers.csv:2  email" in capsys.readouterr().out
