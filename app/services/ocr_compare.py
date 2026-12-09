"""Compare what two readers (DocShield and the text reader) read off the same document, and merge them.

Digits are compared as digits (Devanagari and Latin are the same), dates as dates (a B.S. date is
checked against the calendar), numbers without punctuation, names without case or word order.
Dates and numbers that differ are a warning (a person decides); names that differ are a note.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date

from app.rules.bs_calendar import bs_text_to_ad, parse_bs

AD_DATES = ("date_of_birth_ad", "issue_date_ad", "expiry_date_ad")
BS_DATES = ("date_of_birth_bs", "issue_date_bs")
NUMBERS = ("document_number", "citizenship_number", "foreign_passport_number")
NAMES = ("full_name_en", "full_name_np", "father_name", "mother_name", "grandfather_name")
OTHERS = ("gender", "nationality", "birth_place", "issuing_authority")
COMPARED = (*AD_DATES, *BS_DATES, *NUMBERS, *NAMES, *OTHERS)
SERIOUS = (*AD_DATES, *BS_DATES, *NUMBERS)  # a difference here is a warning
# Family names are what a small model invents when the line is blank, so one reader alone is not enough:
# they are kept only when both readers agree.
CONFIRMED_ONLY = ("father_name", "mother_name", "grandfather_name")

_FEMALE = {"f", "female", "महिला", "स्त्री"}
_MALE = {"m", "male", "पुरुष", "पुरूष"}


def _ascii_digits(text: str) -> str:
    out = []
    for ch in text:
        try:
            out.append(str(unicodedata.digit(ch)) if ch.isdigit() else ch)
        except ValueError:
            out.append(ch)
    return "".join(out)


def _iso(v: str) -> date | None:
    try:
        return date.fromisoformat(_ascii_digits(v).strip()[:10])
    except ValueError:
        return None


def norm(key: str, value: str) -> str:
    v = (value or "").strip()
    if not v:
        return ""
    if key in AD_DATES:
        d = _iso(v)
        return d.isoformat() if d else re.sub(r"[^0-9A-Za-z]", "", _ascii_digits(v)).upper()
    if key in BS_DATES:
        p = parse_bs(v)
        return "%04d-%02d-%02d" % p if p else re.sub(r"[^0-9A-Za-z]", "", _ascii_digits(v)).upper()
    if key in NUMBERS:
        return re.sub(r"[^0-9A-Za-z]", "", _ascii_digits(v)).upper()
    if key == "gender":
        w = unicodedata.normalize("NFC", v).casefold().strip(" ().")
        w = re.split(r"[\s/()]+", w)[0] if w else w
        return "F" if w in _FEMALE else "M" if w in _MALE else w
    text = unicodedata.normalize("NFC", v).casefold()
    text = "".join(ch if (ch.isalpha() or unicodedata.category(ch).startswith("M") or ch.isspace()) else " " for ch in text)
    return " ".join(sorted(text.split()))


def valid(key: str, value: str) -> bool:
    if key in AD_DATES:
        return _iso(value) is not None
    if key in BS_DATES:
        return parse_bs(value) is not None
    return True


def _pick(key: str, a: str, b: str, prefer: str, ctx: dict) -> tuple[str, str]:
    """(value, source) for one field. a = DocShield's, b = the text reader's."""
    if not a:
        return b, "ocr"
    if not b:
        return a, "docshield"
    if norm(key, a) == norm(key, b):
        return a, "both"
    va, vb = valid(key, a), valid(key, b)
    if va != vb:
        return (a, "docshield") if va else (b, "ocr")
    if key in BS_DATES and va and vb and ctx.get(key):
        # both are real B.S. dates: the one that is the same day as the A.D. date wins
        ad = ctx[key]
        ca, cb = bs_text_to_ad(a), bs_text_to_ad(b)
        if (ca == ad) != (cb == ad):
            return (a, "docshield") if ca == ad else (b, "ocr")
    return (a, "docshield") if prefer == "docshield" else (b, "ocr")


def compare(ds_fields: dict | None, ocr_fields: dict | None, ocr_error: str | None = None, prefer: str = "ocr") -> dict:
    """{status, rows, issues, merged}. merged is the fields to use for the rules (None if the reader failed)."""
    if ocr_error or ocr_fields is None:
        return {"status": "error", "error": ocr_error or "no answer", "rows": [], "merged": None,
                "issues": [{"code": "ocr_unavailable", "severity": "warn",
                            "detail": f"The text reader did not answer, so the fields could not be compared ({ocr_error or 'no answer'})."}]}
    a_all, b_all = ds_fields or {}, ocr_fields
    # the A.D. date each B.S. date should equal, when the readers agree on the A.D. one (or only one read it)
    ctx = {}
    for bs_key, ad_key in (("date_of_birth_bs", "date_of_birth_ad"), ("issue_date_bs", "issue_date_ad")):
        ads = {norm(ad_key, v) for v in (a_all.get(ad_key), b_all.get(ad_key)) if v}
        if len(ads) == 1:
            d = _iso(next(iter(ads)))
            if d:
                ctx[bs_key] = d

    merged: dict = {}
    dropped: list[str] = []
    rows: list[dict] = []
    for key in b_all:
        if key in ("mrz_lines", "other_numbers"):
            first, second = (b_all.get(key), a_all.get(key)) if prefer == "ocr" else (a_all.get(key), b_all.get(key))
            merged[key] = first or second or []
            continue
        a, b = str(a_all.get(key) or "").strip(), str(b_all.get(key) or "").strip()
        value, source = _pick(key, a, b, prefer, ctx)
        if key in CONFIRMED_ONLY and source != "both":
            if a or b:
                dropped.append(key)
            value = ""
        merged[key] = value
        if key in COMPARED and (a or b):
            status = "unconfirmed" if key in dropped else "match" if a and b and source == "both" else "docshield_only" if a and not b else "ocr_only" if b and not a else "differ"
            rows.append({"field": key, "docshield": a, "ocr": b, "status": status, "used": value, "source": source})

    differ = [r for r in rows if r["status"] == "differ" and r["field"] not in dropped]
    serious = [r for r in differ if r["field"] in SERIOUS]
    minor = [r for r in differ if r["field"] not in SERIOUS]
    issues = []
    if serious:
        issues.append({"code": "ocr_mismatch", "severity": "warn",
                       "detail": "The two readers disagree on " + "; ".join(f"{r['field']} ({r['docshield']} vs {r['ocr']})" for r in serious) + "."})
    if minor:
        issues.append({"code": "ocr_name_differs", "severity": "note",
                       "detail": "The two readers differ on " + ", ".join(r["field"] for r in minor) + "."})
    if dropped:
        issues.append({"code": "names_unconfirmed", "severity": "note",
                       "detail": "Not used, because the two readers did not agree on them: " + ", ".join(dropped) + "."})
    return {"status": "compared", "rows": rows, "issues": issues, "merged": merged}
