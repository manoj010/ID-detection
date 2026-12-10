"""Comparing the identity on two documents of the same customer. Pure functions, no database.

Data that does not age (date of birth, citizenship number, parents' names) carries the identity.
The face confirms it, with a threshold that loosens as the years between the two photos grow.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date
from difflib import SequenceMatcher

from app.rules.translit import to_latin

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

_PERSON_FIELDS = {"full_name_en", "full_name_np", "father_name", "mother_name",
                  "date_of_birth_ad", "date_of_birth_bs", "gender"}
# Fields a document side never prints. A reader that fills them anyway has read something else
# (the back of a National ID prints the address where a name would be), so they are ignored.
NOT_ON_SIDE = {
    "national_id_back": _PERSON_FIELDS,
    "drivers_license_back": _PERSON_FIELDS,
}

_BS_MONTHS = {
    1: ("बैशाख", "वैशाख", "baisakh", "baishakh", "vaisakh"),
    2: ("जेठ", "जेष्ठ", "jestha", "jeth"),
    3: ("असार", "आषाढ", "asar", "ashadh", "asadh"),
    4: ("साउन", "श्रावण", "shrawan", "saun", "srawan"),
    5: ("भदौ", "भाद्र", "bhadra", "bhadau"),
    6: ("असोज", "आश्विन", "ashwin", "asoj", "aswin"),
    7: ("कात्तिक", "कार्तिक", "kartik", "kattik"),
    8: ("मंसिर", "मङ्सिर", "मार्ग", "mangsir", "mansir"),
    9: ("पुस", "पौष", "poush", "push", "paush"),
    10: ("माघ", "magh"),
    11: ("फागुन", "फाल्गुन", "falgun", "fagun", "phagun"),
    12: ("चैत", "चैत्र", "chaitra", "chait"),
}

_GENDER = {"m": "M", "male": "M", "पुरुष": "M", "f": "F", "female": "F", "महिला": "F", "स्त्री": "F"}


# Printed captions a reader sometimes copies instead of the value next to them
_LABEL_WORDS = {
    "nationality", "date", "of", "issue", "birth", "full", "name", "names", "sex", "gender", "surname", "given",
    "father", "fathers", "father's", "mother", "mothers", "mother's", "address", "permanent", "citizenship",
    "number", "no", "type", "signature", "holder", "holder's", "card", "issuing", "officer", "nin", "cc", "can",
    "district", "expiry", "national", "identity",
}


def _is_label(value) -> bool:
    words = re.findall(r"[a-z']+", str(value).lower())
    return bool(words) and not re.search(r"\d", str(value)) and all(w in _LABEL_WORDS for w in words)


def usable(fields: dict | None, doc_type: str | None) -> dict:
    """The fields this document side can actually carry, without captions copied as values."""
    drop = NOT_ON_SIDE.get(doc_type or "", set())
    return {k: v for k, v in (fields or {}).items()
            if k not in drop and not (isinstance(v, str) and _is_label(v))}


def digits(value) -> str:
    """Devanagari digits to ASCII."""
    return str(value or "").translate(_DEVANAGARI_DIGITS)


def norm_number(value) -> str:
    return re.sub(r"[^A-Z0-9]", "", digits(value).upper())


def norm_gender(value) -> str:
    return _GENDER.get(str(value or "").strip().lower(), "")


def norm_bs_date(value) -> str:
    """'२०५८-१०-०४' / '2058/10/4' / '२०७९ कार्तिक १५' -> 'YYYY-MM-DD'.
    Empty unless it is a plausible B.S. date for a living person (year 1990-2100 = A.D. 1933 on;
    month 1-12, day 1-32), which also rejects A.D. dates put in a B.S. field."""
    text = digits(value).lower()
    month = next((m for m, names in _BS_MONTHS.items() if any(n in text for n in names)), None)
    parts = re.findall(r"\d+", text)
    if month is not None and len(parts) == 2:
        y, d = (parts if len(parts[0]) == 4 else parts[::-1])
        m = month
    elif len(parts) == 3 and len(parts[0]) == 4:
        y, m, d = parts
    else:
        return ""
    y, m, d = int(y), int(m), int(d)
    if not (1990 <= y <= 2100 and 1 <= m <= 12 and 1 <= d <= 32):
        return ""
    return f"{y}-{m:02d}-{d:02d}"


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
        # व is written b, v or w in English (Bishnu / Vishnu), so all three fold to b
        for a, b in (("aa", "a"), ("ee", "i"), ("oo", "u"), ("w", "b"), ("v", "b"), ("ph", "f"), ("sh", "s")):
            s = s.replace(a, b)
    return " ".join(sorted(s.split()))


def same_script(a: str, b: str) -> bool:
    return bool(_DEVANAGARI.search(a)) == bool(_DEVANAGARI.search(b))


def name_compare(a, b) -> tuple[float | None, bool]:
    """(similarity 0..1 or None, cross_script). A Devanagari name compared with a Latin one is
    transliterated first; that is less certain, so callers judge it more gently."""
    if not (a and b):
        return None, False
    a, b = str(a), str(b)
    cross = not same_script(a, b)
    if cross:
        a, b = (to_latin(a) if _DEVANAGARI.search(a) else a), (to_latin(b) if _DEVANAGARI.search(b) else b)
    na, nb = norm_name(a), norm_name(b)
    if not na or not nb:
        return None, cross
    return SequenceMatcher(None, na, nb).ratio(), cross


def name_similarity(a, b) -> float | None:
    return name_compare(a, b)[0]


def citizenship_number(fields: dict, doc_type: str | None) -> str:
    """The citizenship certificate number printed on this document, normalised, or ''."""
    n = norm_number(fields.get("citizenship_number"))
    if not n and (doc_type or "").startswith(CITIZENSHIP_PREFIX):
        n = norm_number(fields.get("document_number"))
    return n


def age_at_photo(fields: dict, doc_type: str | None = None) -> float | None:
    """Holder's age when the document was issued (≈ when the photo was taken), in years."""
    fields = usable(fields, doc_type)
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
    a, b = usable(a, a_type), usable(b, b_type)

    def add(code, severity, detail, field):
        issues.append({"code": code, "severity": severity, "detail": detail, "field": field})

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
                add("dob_mismatch", "fail", f"Date of birth ({label}) is {x} here but {y} on the earlier document.", key)

    x, y = citizenship_number(a, a_type), citizenship_number(b, b_type)
    if x and y:
        record("citizenship_number", x, y, "match" if x == y else "differs")
        if x != y:
            add("citizenship_number_mismatch", "fail", f"Citizenship number is {x} here but {y} on the earlier document.",
                "citizenship_number")

    x, y = norm_gender(a.get("gender")), norm_gender(b.get("gender"))
    if x and y:
        record("gender", x, y, "match" if x == y else "differs")
        if x != y:
            add("gender_mismatch", "warn", f"Gender is {x} here but {y} on the earlier document.", "gender")

    def judge_name(key, label, x, y):
        score, cross = name_compare(x, y)
        if score is None:
            return
        if cross:  # transliterated: match from 0.8, and only a very different name needs a person
            status = "match" if score >= 0.8 else "variant" if score >= 0.4 else "differs"
        else:
            status = "match" if score >= 0.85 else "variant" if score >= 0.6 else "differs"
        out[key] = {"this": x, "other": y, "status": status, "score": round(score, 2), "cross_script": cross}
        if status == "differs":
            add("name_mismatch", "warn", f"The {label} is '{x}' here but '{y}' on the earlier document.", key)
        elif status == "variant":
            add("name_variant", "note", f"The {label} is spelled '{x}' here and '{y}' on the earlier document.", key)

    # The holder's name: same script where both documents have it, otherwise English against Nepali
    en_a, np_a, en_b, np_b = (a.get("full_name_en") or "", a.get("full_name_np") or "",
                              b.get("full_name_en") or "", b.get("full_name_np") or "")
    if en_a and en_b:
        judge_name("full_name_en", "name", en_a, en_b)
    if np_a and np_b:
        judge_name("full_name_np", "name (Nepali)", np_a, np_b)
    if not (en_a and en_b) and not (np_a and np_b):
        x, y = (en_a, np_b) if en_a and np_b else (np_a, en_b)
        if x and y:
            judge_name("full_name", "name", x, y)
    for key in ("father_name", "mother_name"):
        judge_name(key, NAME_FIELDS[key], a.get(key) or "", b.get(key) or "")
    return out, issues


# (similarity, percent): "clearly different" ends at 35%, "same person" starts at 80% with the default
# limits, 0.7 or more is 100%. Fixed, so a limit typed as a % means the same on every screen (ui/app.js too).
PERCENT_POINTS = ((0.0, 0.0), (0.12, 35.0), (0.35, 80.0), (0.7, 100.0))


def match_percent(sim: float) -> int:
    """A 0-100 score for a face similarity (cosine, -1..1), to read at a glance. It is not a probability."""
    points = PERCENT_POINTS
    if sim <= 0:
        return 0
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if sim <= x1:
            return round(y0 + (y1 - y0) * (sim - x0) / (x1 - x0))
    return 100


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
