"""Machine-readable zone checks (ICAO 9303).

Passports (TD3: 2 lines x 44) and ID cards (TD1: 3 lines x 30) carry check digits.
An edit to the number, birth date or expiry that forgets to recompute them fails here.
This proves tampering; a pass does not prove the document is genuine.
"""

from __future__ import annotations

import re
from datetime import date

_WEIGHTS = (7, 3, 1)


def _value(ch: str) -> int:
    if ch.isdigit():
        return int(ch)
    if "A" <= ch <= "Z":
        return ord(ch) - 55
    return 0  # '<' filler


def check_digit(field: str) -> str:
    return str(sum(_value(c) * _WEIGHTS[i % 3] for i, c in enumerate(field)) % 10)


def clean_lines(lines: list[str]) -> list[str]:
    """Upper-case, drop spaces, map common look-alikes the reader may produce, keep MRZ lines only."""
    out = []
    for raw in lines or []:
        s = re.sub(r"\s+", "", str(raw).upper()).replace("«", "<").replace("‹", "<")
        if len(s) >= 28 and re.fullmatch(r"[A-Z0-9<]+", s):
            out.append(s)
    return out


def _yymmdd(s: str, *, future_ok: bool) -> str | None:
    """YYMMDD -> ISO date. Birth dates are put in the past; expiry dates may be in the future."""
    if not re.fullmatch(r"\d{6}", s):
        return None
    yy, mm, dd = int(s[:2]), int(s[2:4]), int(s[4:])
    this = date.today().year % 100
    century = 2000 if (yy <= this + (20 if future_ok else 0)) else 1900
    try:
        return date(century + yy, mm, dd).isoformat()
    except ValueError:
        return None


def _digit_ok(field: str, digit: str, *, optional: bool = False) -> bool:
    # an empty optional field may carry '<' or '0' as its check digit
    if optional and set(field) <= {"<"}:
        return digit in ("<", "0")
    return check_digit(field) == digit


def validate(lines: list[str]) -> dict:
    lines = clean_lines(lines)
    if len(lines) >= 2 and len(lines[-2]) == 44 and len(lines[-1]) == 44:
        return _td3(lines[-2], lines[-1])
    if len(lines) >= 3 and all(len(x) == 30 for x in lines[-3:]):
        return _td1(*lines[-3:])
    if lines:
        return {"status": "unreadable", "detail": "MRZ found but the lines have the wrong length.", "lines": lines}
    return {"status": "not_found"}


def _result(fmt: str, checks: dict, parsed: dict, lines: list[str]) -> dict:
    failed = [k for k, ok in checks.items() if not ok]
    return {"status": "fail" if failed else "pass", "format": fmt, "checks": checks,
            "failed": failed, "parsed": parsed, "lines": lines}


def _td3(l1: str, l2: str) -> dict:
    number, nat, dob, sex, exp, personal = l2[0:9], l2[10:13], l2[13:19], l2[20], l2[21:27], l2[28:42]
    checks = {
        "document_number": _digit_ok(number, l2[9]),
        "birth_date": _digit_ok(dob, l2[19]),
        "expiry_date": _digit_ok(exp, l2[27]),
        "personal_number": _digit_ok(personal, l2[42], optional=True),
        "composite": check_digit(l2[0:10] + l2[13:20] + l2[21:43]) == l2[43],
    }
    surname, _, given = l1[5:].partition("<<")
    parsed = {
        "document_type": l1[0:2].strip("<"), "issuing_country": l1[2:5].strip("<"),
        "surname": surname.replace("<", " ").strip(), "given_names": given.replace("<", " ").strip(),
        "document_number": number.strip("<"), "nationality": nat.strip("<"), "sex": sex.strip("<"),
        "birth_date": _yymmdd(dob, future_ok=False), "expiry_date": _yymmdd(exp, future_ok=True),
    }
    return _result("TD3", checks, parsed, [l1, l2])


def _td1(l1: str, l2: str, l3: str) -> dict:
    number, dob, sex, exp = l1[5:14], l2[0:6], l2[7], l2[8:14]
    checks = {
        "document_number": _digit_ok(number, l1[14]),
        "birth_date": _digit_ok(dob, l2[6]),
        "expiry_date": _digit_ok(exp, l2[14]),
        "composite": check_digit(l1[5:30] + l2[0:7] + l2[8:15] + l2[18:29]) == l2[29],
    }
    surname, _, given = l3.partition("<<")
    parsed = {
        "document_type": l1[0:2].strip("<"), "issuing_country": l1[2:5].strip("<"),
        "surname": surname.replace("<", " ").strip(), "given_names": given.replace("<", " ").strip(),
        "document_number": number.strip("<"), "nationality": l2[15:18].strip("<"), "sex": sex.strip("<"),
        "birth_date": _yymmdd(dob, future_ok=False), "expiry_date": _yymmdd(exp, future_ok=True),
    }
    return _result("TD1", checks, parsed, [l1, l2, l3])
