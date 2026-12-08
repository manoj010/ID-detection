"""Comparing the identity on two documents of the same customer. Pure functions, no database.

Data that does not age (date of birth, citizenship number, parents' names) carries the identity.
The face confirms it, with a threshold that loosens as the years between the two photos grow.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from difflib import SequenceMatcher

_DEVANAGARI_DIGITS = str.maketrans("०१२३४५६७८९", "0123456789")
_DEVANAGARI = re.compile(r"[ऀ-ॿ]")

# A citizenship certificate's number is its document number
CITIZENSHIP_PREFIX = "citizenship"

NAME_FIELDS = {
    "full_name_en": "name",
    "full_name_np": "name (Nepali)",
    "father_name": "father's name",
    "mother_name": "mother's name",
}


def digits(value) -> str:
    """Devanagari digits to ASCII."""
    return str(value or "").translate(_DEVANAGARI_DIGITS)


def norm_number(value) -> str:
    return re.sub(r"[^A-Z0-9]", "", digits(value).upper())


def norm_bs_date(value) -> str:
    """'२०५८-१०-०४' / '2058/10/4' -> '2058-10-04'. Empty if it does not look like a date."""
    parts = re.findall(r"\d+", digits(value))
    if len(parts) != 3 or len(parts[0]) != 4:
        return ""
    y, m, d = parts
    return f"{y}-{int(m):02d}-{int(d):02d}"


def parse_ad(value) -> date | None:
    try:
        return date.fromisoformat(digits(value).strip()[:10]) if value else None
    except ValueError:
        return None


def approx_ad_year_from_bs(value) -> int | None:
    """Approximate A.D. year of a B.S. date (the B.S. year starts in mid-April). Good to a year:
    enough to estimate an age, not to compare dates."""
    bs = norm_bs_date(value)
    if not bs:
        return None
    y, m = int(bs[:4]), int(bs[5:7])
    return y - 57 if m <= 9 else y - 56


def norm_name(value) -> str:
    s = unicodedata.normalize("NFC", str(value or "")).lower()
    s = re.sub(r"[^\w\s]", " ", s)
    if not _DEVANAGARI.search(s):
        # common romanisation variants of Nepali names
        for a, b in (("aa", "a"), ("ee", "i"), ("oo", "u"), ("w", "v"), ("ph", "f"), ("sh", "s")):
            s = s.replace(a, b)
    return " ".join(sorted(s.split()))


def same_script(a: str, b: str) -> bool:
    return bool(_DEVANAGARI.search(a)) == bool(_DEVANAGARI.search(b))


def name_similarity(a, b) -> float | None:
    """0..1, or None when the two are in different scripts (no transliteration yet)."""
    if not (a and b) or not same_script(str(a), str(b)):
        return None
    na, nb = norm_name(a), norm_name(b)
    if not na or not nb:
        return None
    return SequenceMatcher(None, na, nb).ratio()


def citizenship_number(fields: dict, doc_type: str | None) -> str:
    """The citizenship certificate number printed on this document, normalised, or ''."""
    n = norm_number(fields.get("citizenship_number"))
    if not n and (doc_type or "").startswith(CITIZENSHIP_PREFIX):
        n = norm_number(fields.get("document_number"))
    return n


def age_at_photo(fields: dict) -> float | None:
    """Holder's age when the document was issued (≈ when the photo was taken), in years."""
    dob = parse_ad(fields.get("date_of_birth_ad"))
    dob_year = dob.year + (dob.timetuple().tm_yday / 366) if dob else approx_ad_year_from_bs(fields.get("date_of_birth_bs"))
    issued = parse_ad(fields.get("issue_date_ad"))
    issued_year = issued.year + (issued.timetuple().tm_yday / 366) if issued else approx_ad_year_from_bs(fields.get("issue_date_bs"))
    if dob_year is None or issued_year is None or issued_year < dob_year:
        return None
    return round(issued_year - dob_year, 1)


def compare_fields(a: dict, a_type: str | None, b: dict, b_type: str | None) -> tuple[dict, list[dict]]:
    """Compare the data on two documents. Returns (per-field result, issues)."""
    out: dict = {}
    issues: list[dict] = []

    def add(code, severity, detail):
        issues.append({"code": code, "severity": severity, "detail": detail})

    def record(key, this, other, status, score=None):
        out[key] = {"this": this, "other": other, "status": status, **({"score": round(score, 2)} if score is not None else {})}

    # Date of birth (A.D. and B.S. are compared separately; B.S. is not converted)
    for key, label, norm in (("date_of_birth_ad", "A.D.", lambda v: str(parse_ad(v) or "")),
                             ("date_of_birth_bs", "B.S.", norm_bs_date)):
        x, y = norm(a.get(key)), norm(b.get(key))
        if x and y:
            ok = x == y
            record(key, x, y, "match" if ok else "differs")
            if not ok:
                add("dob_mismatch", "fail", f"Date of birth ({label}) is {x} here but {y} on the earlier document.")

    x, y = citizenship_number(a, a_type), citizenship_number(b, b_type)
    if x and y:
        record("citizenship_number", x, y, "match" if x == y else "differs")
        if x != y:
            add("citizenship_number_mismatch", "fail", f"Citizenship number is {x} here but {y} on the earlier document.")

    x, y = str(a.get("gender") or "").strip().upper()[:1], str(b.get("gender") or "").strip().upper()[:1]
    if x in ("M", "F") and y in ("M", "F"):
        record("gender", x, y, "match" if x == y else "differs")
        if x != y:
            add("gender_mismatch", "warn", f"Gender is {x} here but {y} on the earlier document.")

    for key, label in NAME_FIELDS.items():
        x, y = a.get(key) or "", b.get(key) or ""
        score = name_similarity(x, y)
        if score is None:
            continue
        status = "match" if score >= 0.85 else "variant" if score >= 0.6 else "differs"
        record(key, x, y, status, score)
        if status == "differs":
            add("name_mismatch", "warn", f"The {label} is '{x}' here but '{y}' on the earlier document.")
        elif status == "variant":
            add("name_variant", "note", f"The {label} is spelled '{x}' here and '{y}' on the earlier document.")
    return out, issues


def judge_face(sim: float, age_gap: float | None, data_clash: bool, s) -> tuple[str, dict | None]:
    """Classify a face similarity between two documents of one customer.

    Returns (match | weak | different, issue or None). The threshold drops for photos taken
    years apart; across a large gap a weak or failed match is never more than a warning."""
    large = age_gap is not None and age_gap >= s.face_large_age_gap_years
    threshold = s.face_match_threshold_aged if large else s.face_match_threshold
    gap_txt = f"{age_gap:.0f} years apart" if age_gap is not None else "an unknown time apart"
    if sim >= threshold:
        if data_clash:
            return "match", {"code": "same_face_different_identity", "severity": "fail",
                             "detail": f"Same face as the earlier document (similarity {sim:.2f}), but the identity data differs."}
        return "match", None
    if sim < s.face_different_threshold:
        sev = "fail" if age_gap is not None and not large and not data_clash else "warn"
        return "different", {"code": "face_mismatch", "severity": sev,
                             "detail": f"The photo does not match the earlier document (similarity {sim:.2f}; photos {gap_txt})."}
    if large:
        return "weak", {"code": "face_weak_match_age_gap", "severity": "note",
                        "detail": f"Weak face match (similarity {sim:.2f}), expected for photos {gap_txt}."}
    return "weak", {"code": "face_weak_match", "severity": "warn",
                    "detail": f"Weak face match with the earlier document (similarity {sim:.2f}; photos {gap_txt})."}
