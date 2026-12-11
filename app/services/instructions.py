"""Rules and instructions that steer the checks.

Two kinds, both set from the API/UI and stored in the `rules` table:

  prompt  text added to what DocShield is asked. A 7B vision model follows these loosely,
          so they guide it but cannot be relied on alone.
  field   a test run in code on the fields DocShield read from the document. Reliable: a failed
          test adds an issue (fail = suspected fake, warn = needs a person, note = shown only).

The defaults below are copied into the table on start-up. Staff can switch them off or edit them,
but not delete them (a deleted default would come back on the next start). "Restore defaults"
(POST /v1/rules/reset-defaults) puts every default back as shipped.

The instruction (prompt) defaults ship OFF. Tested with docshield-7b: a block of rules in the prompt
made it invent field values (a digit in a name, a zero document number, a B.S. date copied from the
A.D. one) and call a genuine National ID fake, while without them it read the same card correctly.
The field tests do not have that problem, so they ship on.
"""

from __future__ import annotations

import re
import time
from types import SimpleNamespace
import unicodedata
from collections import Counter

import regex
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engines.docshield import FIELD_KEYS
from app.rules.bs_calendar import bs_text_to_ad
from app.rules.fields import resolved_date
from app.rules.nepali_digits import to_english_digits
from app.models import Rule

KINDS = ("prompt", "field")
SEVERITIES = ("fail", "warn", "note")

# op -> (what it checks, needs an argument?)
OPS = {
    "required": ("The field must not be empty", False),
    "no_digits": ("The field must contain no digits (for names)", False),
    "no_placeholder": ("No placeholder values: 0000000000, 1111111, SAMPLE, XXXX…", False),
    "matches": ("The field must match this regular expression", True),
    "not_matches": ("The field must NOT match this regular expression", True),
    "min_length": ("The field must be at least this many characters", True),
    # date tests work on a date's B.S. and A.D. forms together (field = date_of_birth and/or issue_date)
    "bs_ad_match": ("The B.S. and A.D. forms of the date printed on the document are the same day", False),
    "min_age_at_issue": ("The holder is at least this many years old on the issue date (value = years, e.g. 16)", True),
}
DATE_OPS = ("bs_ad_match", "min_age_at_issue")
DATE_BASES = ["date_of_birth", "issue_date"]
# Fields a rule can test: the ones DocShield reads, plus the list of other numbers on the card
RULE_FIELDS = [*FIELD_KEYS, "other_numbers"]
DATE_FIELDS = DATE_BASES  # what the date tests take as "field"

MAX_VALUE = 300  # characters of a value that custom regular expressions are run on

# Shipped rules. `builtin_key` identifies them; they are only added when missing.
DEFAULT_RULES: list[dict] = [
    {
        "builtin_key": "names_are_names", "kind": "prompt", "doc_type": None,
        "name": "Name fields hold names",
        "text": "A name that is printed on the document must be a person's name: letters only. A number, a code, a "
                "date or a place printed as a name is a sign of forgery. Many documents print no parents' or "
                "grandfather's name: a name line the document does not have is not a problem.",
    },
    {
        "builtin_key": "values_match_labels", "kind": "prompt", "doc_type": None,
        "name": "Values sit under their own label",
        "text": "Each value must sit next to or under its own printed label. A name where a place is expected (or the "
                "reverse), a date in a number field, or text shifted into the wrong field is a sign of forgery.",
    },
    {
        "builtin_key": "no_placeholder_text", "kind": "prompt", "doc_type": None,
        "name": "No template placeholders",
        "text": "Numbers must look real. A number made only of zeros, of one repeated digit or of a counting "
                "sequence, or the words SAMPLE or TEST, is a placeholder left over from a template.",
    },
    {
        "builtin_key": "photo_blends", "kind": "prompt", "doc_type": None,
        "name": "Photo belongs to the card",
        "text": "The holder's photo must have the same print quality, colour tone, sharpness and paper texture as the "
                "rest of the document. A sharper, brighter or differently lit portrait on an older looking template "
                "suggests the photo was replaced.",
    },
    {
        "builtin_key": "citizenship_layout", "kind": "prompt", "doc_type": "citizenship",
        "name": "Citizenship certificate layout",
        "text": "A citizenship certificate lists the certificate number, the full name (Nepali and English), the place "
                "of birth, the permanent address, the parents' names, the issuing office and an officer's signature and "
                "stamp. A Non-Resident Nepali certificate also lists the foreign passport number, the country of "
                "nationality and the ancestral details (father, mother, grandfather) with real citizenship numbers. "
                "Blank or missing sections are suspicious.",
    },
    {
        "builtin_key": "names_no_digits", "kind": "field", "doc_type": None,
        "name": "Names contain no digits",
        "field": "full_name_en,full_name_np,father_name,mother_name,grandfather_name", "op": "no_digits",
        # warn, not fail: a digit in a name is often the model copying an address line, so a person looks
        "severity": "warn", "text": "A name field contains digits.",
    },
    {
        "builtin_key": "no_placeholder_values", "kind": "field", "doc_type": None,
        "name": "No placeholder values",
        "field": "*", "op": "no_placeholder",
        "severity": "fail", "text": "A field holds a placeholder (all zeros, a repeated digit, or sample text).",
    },
    {
        "builtin_key": "dob_bs_ad_match", "kind": "field", "doc_type": None,
        "name": "Birth date: B.S. and A.D. agree",
        "field": "date_of_birth", "op": "bs_ad_match",
        "severity": "fail", "text": "The B.S. and A.D. birth dates are not the same day.",
    },
    {
        "builtin_key": "issue_bs_ad_match", "kind": "field", "doc_type": None,
        "name": "Issue date: B.S. and A.D. agree",
        "field": "issue_date", "op": "bs_ad_match",
        "severity": "fail", "text": "The B.S. and A.D. issue dates are not the same day.",
    },
    {
        "builtin_key": "min_age_at_issue", "kind": "field", "doc_type": None,
        "name": "Holder was at least 16 on the issue date",
        "field": "date_of_birth,issue_date", "op": "min_age_at_issue", "pattern": "16",
        "severity": "fail", "text": "The holder was under the minimum age when the document was issued.",
    },
    {
        "builtin_key": "citizenship_name_required", "kind": "field", "doc_type": "citizenship",
        "name": "Citizenship certificate shows the holder's name",
        "field": "full_name_en,full_name_np", "op": "required",
        "severity": "warn", "text": "No holder name could be read.",
    },
]


# ── Storage ──────────────────────────────────────────────────────────────

def default_values(d: dict) -> dict:
    """A default rule as column values: prompt rules ship off, field tests on."""
    return {"enabled": d["kind"] != "prompt", "created_by": "default", **d}


def seed_defaults(db: Session, reset: bool = False) -> int:
    """Add the shipped rules that are missing. Existing ones (edited or switched off) are left alone,
    unless reset=True, which puts every default back as shipped. Returns how many were added or reset."""
    have = {r.builtin_key: r for r in db.scalars(select(Rule).where(Rule.builtin_key.is_not(None))).all()}
    changed = 0
    for d in DEFAULT_RULES:
        values = default_values(d)
        row = have.get(d["builtin_key"])
        if row is None:
            db.add(Rule(**values))
            changed += 1
        elif reset:
            for k, v in {"doc_type": None, "field": None, "op": None, "pattern": None, **values}.items():
                setattr(row, k, v)
            changed += 1
    if changed:
        db.commit()
    return changed


def applies(rule: Rule, doc_type: str | None) -> bool:
    """A rule with no document type applies to everything; "citizenship" covers both sides."""
    if not rule.doc_type:
        return True
    dt = (doc_type or "").strip()
    return dt == rule.doc_type or dt.startswith(rule.doc_type + "_")


def active_rules(db: Session, doc_type: str | None, kind: str, overrides: dict | None = None) -> list[Rule]:
    """The enabled rules of this kind that apply. `overrides` is a profile's {rule key: {enabled, pattern, severity}};
    a changed rule is returned as a plain copy so the stored rule is never touched."""
    rows = db.scalars(select(Rule).where(Rule.kind == kind).order_by(Rule.created_at, Rule.name)).all()
    out = []
    for r in rows:
        o = (overrides or {}).get(r.builtin_key or r.id) or {}
        if not o.get("enabled", r.enabled) or not applies(r, doc_type):
            continue
        if "pattern" in o or "severity" in o:
            data = {c.name: getattr(r, c.name) for c in Rule.__table__.columns}
            data.update({k: o[k] for k in ("pattern", "severity") if k in o})
            r = SimpleNamespace(**data)
        out.append(r)
    return out


def prompt_instructions(db: Session, doc_type: str | None, overrides: dict | None = None) -> list[dict]:
    """What goes to DocShield: [{name, text}] for the prompt rules that apply and are on (for this profile)."""
    return [{"name": r.name, "text": r.text} for r in active_rules(db, doc_type, "prompt", overrides)]


# ── Validation ───────────────────────────────────────────────────────────

# Patterns are written by project owners. Python's own `re` cannot be interrupted, so a bad one such as
# (a|a)*$ would hold a worker for ever; `regex` takes a time limit.
MAX_PATTERN = 255
PATTERN_SECONDS = 0.25  # what one rule may spend on one document


def check_pattern(pattern: str) -> None:
    """Raises ValueError with a message for the user."""
    if len(pattern) > MAX_PATTERN:
        raise ValueError(f"Keep the pattern under {MAX_PATTERN} characters.")
    try:
        regex.compile(pattern)
    except Exception as exc:  # regex.error, but a hostile pattern can also overflow or recurse
        raise ValueError(f"Not a valid regular expression: {exc}.") from exc


def clean(data: dict) -> dict:
    """Validate and tidy the fields of a rule. Raises ValueError with a message for the user."""
    out = dict(data)
    out["name"] = (out.get("name") or "").strip()
    if not out["name"]:
        raise ValueError("A rule needs a name.")
    if out.get("kind") not in KINDS:
        raise ValueError("kind must be 'prompt' or 'field'.")
    if out.get("severity", "fail") not in SEVERITIES:
        raise ValueError("severity must be fail, warn or note.")
    out["severity"] = out.get("severity", "fail")
    out["text"] = (out.get("text") or "").strip()
    dt = re.sub(r"[^a-z0-9]+", "_", (out.get("doc_type") or "").strip().lower()).strip("_")
    out["doc_type"] = dt or None

    if out["kind"] == "prompt":
        if not out["text"]:
            raise ValueError("Write the instruction for the AI reader.")
        if len(out["text"]) > 1000:
            raise ValueError("Keep the instruction under 1000 characters; a long prompt slows the check down.")
        out.update(field=None, op=None, pattern=None)
        return out

    fields = [f.strip() for f in (out.get("field") or "").split(",") if f.strip()]
    if not fields:
        raise ValueError("Pick the field(s) to test, or * for all.")
    op = out.get("op")
    allowed = DATE_BASES if op in DATE_OPS else RULE_FIELDS
    bad = [f for f in fields if (f != "*" or op in DATE_OPS) and f not in allowed]
    if bad:
        raise ValueError(f"Unknown field(s): {', '.join(bad)}.")
    out["field"] = ",".join(fields)
    if op not in OPS:
        raise ValueError(f"op must be one of: {', '.join(OPS)}.")
    pattern = (out.get("pattern") or "").strip()
    if OPS[op][1] and not pattern:
        raise ValueError(f"'{op}' needs a value (a regular expression, or a number for min_length).")
    if op in ("matches", "not_matches"):
        check_pattern(pattern)
    if op in ("min_length", "min_age_at_issue") and not pattern.isdigit():
        raise ValueError(f"{op} needs a whole number.")
    out["pattern"] = pattern or None
    out["text"] = out["text"] or f"{out['name']} failed."
    return out


# ── Field tests ──────────────────────────────────────────────────────────

_PLACEHOLDER_WORDS = re.compile(r"\b(x{3,}|sample|specimen|dummy|lorem|ipsum|test(?:ing)?)\b", re.I)


def _digits(value: str) -> str:
    """The digits in a value, Devanagari ones turned into 0-9."""
    return "".join(ch for ch in to_english_digits(value) if ch.isascii() and ch.isdigit())


def is_placeholder(value: str) -> bool:
    """All zeros or one digit repeated (>= 85% of 8+ digits), a straight counting run, or sample text."""
    if _PLACEHOLDER_WORDS.search(value):
        return True
    d = _digits(value)
    if len(d) < 8:
        return False
    if Counter(d).most_common(1)[0][1] / len(d) >= 0.85:
        return True
    return d in "01234567890123456789" or d in "98765432109876543210"


def _values(fields: dict, names: list[str]) -> list[tuple[str, str]]:
    """(field, value) pairs to test. "*" means every field that has a value."""
    keys = RULE_FIELDS if names == ["*"] else names
    out = []
    for k in keys:
        v = fields.get(k)
        for item in (v if isinstance(v, list) else [v]):
            s = str(item or "").strip()
            if s:
                out.append((k, s[:MAX_VALUE]))
    return out


def _fails(rule: Rule, field: str, value: str, seconds: float) -> bool:
    op, arg = rule.op, rule.pattern or ""
    if op == "no_digits":
        return any(ch.isdigit() for ch in value)
    if op == "no_placeholder":
        return is_placeholder(value)
    if op == "matches":
        return regex.search(arg, value, timeout=seconds) is None
    if op == "not_matches":
        return regex.search(arg, value, timeout=seconds) is not None
    if op == "min_length":
        return len(value) < int(arg)
    return False


def _date_issue(rule: Rule, fields: dict) -> str | None:
    """Detail of what is wrong for a date test, or None when it passes or cannot be judged."""
    names = [f.strip() for f in (rule.field or "").split(",") if f.strip()]
    if rule.op == "bs_ad_match":
        for base in names:
            printed = _iso(fields.get(f"{base}_ad"))
            bs_text = str(fields.get(f"{base}_bs") or "").strip()
            from_bs = bs_text_to_ad(bs_text)
            if printed and from_bs and printed != from_bs:
                return f"{base}: B.S. {bs_text} is {from_bs}, but the A.D. date printed is {printed}"
            if printed and not from_bs:
                year = _bs_year(bs_text)
                # a year outside the calendar table (2000-2090) is wrong or misread; B.S. is A.D. + 56 or 57
                if year and abs(year - 57 - printed.year) > 1:
                    return f"{base}: B.S. year {year} is about A.D. {year - 57}, but the A.D. date printed is {printed} (the B.S. date may be misread)"
        return None
    if rule.op == "min_age_at_issue":
        dob, issued = resolved_date(fields, "date_of_birth"), resolved_date(fields, "issue_date")
        if dob and issued:
            age = issued.year - dob.year - ((issued.month, issued.day) < (dob.month, dob.day))
            if age < int(rule.pattern or 16):
                return f"born {dob}, issued {issued}: the holder was {age}, minimum {int(rule.pattern or 16)}"
    return None


def _bs_year(text: str) -> int | None:
    """The 4-digit year in a printed B.S. date, when the date as a whole cannot be converted."""
    from app.rules.bs_calendar import _digits
    if bs_text_to_ad(text):
        return None
    years = [int(n) for n in re.findall(r"\d{4}", _digits(str(text or "")))]
    from app.rules.bs_calendar import FIRST_YEAR, LAST_YEAR
    # inside the table the date is just misread (month 90): not judged; outside it the year cannot be right
    return years[0] if years and 1800 <= years[0] <= 2200 and not FIRST_YEAR <= years[0] <= LAST_YEAR else None


def _iso(v):
    from datetime import date
    try:
        return date.fromisoformat(str(v).strip()[:10]) if v else None
    except ValueError:
        return None


def check_fields(rules: list[Rule], fields: dict | None) -> list[dict]:
    """Run the field rules on what DocShield read. Returns issues like app.rules.fields.check does."""
    fields = fields or {}
    issues: list[dict] = []
    for rule in rules:
        names = [f.strip() for f in (rule.field or "").split(",") if f.strip()]
        if rule.op in DATE_OPS:
            detail = _date_issue(rule, fields)
            if detail:
                issues.append(_issue(rule, f"{rule.text} ({detail})"))
            continue
        if rule.op == "required":
            empty = [n for n in names if n != "*" and not str(fields.get(n) or "").strip()]
            # several fields = any one of them is enough ("full_name_en,full_name_np")
            if names and len(empty) == len(names):
                issues.append(_issue(rule, f"{rule.text} ({', '.join(empty)} empty)"))
            continue
        deadline = time.monotonic() + PATTERN_SECONDS
        try:
            bad = [(f, v) for f, v in _values(fields, names) if _fails(rule, f, v, max(0.001, deadline - time.monotonic()))]
        except TimeoutError:  # not tested, so a person has to look, whatever the rule's severity
            issues.append({**_issue(rule, f"{rule.name}: the pattern took too long to run, so it was not tested. Simplify it."),
                           "severity": "warn"})
            continue
        if bad:
            shown = "; ".join(f"{f}: {v[:60]}" for f, v in bad[:3])
            issues.append(_issue(rule, f"{rule.text} ({shown})"))
    return issues


def _issue(rule: Rule, detail: str) -> dict:
    return {"code": rule.builtin_key or f"rule_{rule.id[:8]}", "severity": rule.severity, "detail": detail, "rule": rule.name}


def serialize(rule: Rule) -> dict:
    return {
        "id": rule.id, "builtin": bool(rule.builtin_key), "key": rule.builtin_key, "name": rule.name, "kind": rule.kind,
        "doc_type": rule.doc_type, "text": rule.text, "field": rule.field, "op": rule.op, "pattern": rule.pattern,
        "severity": rule.severity, "enabled": rule.enabled, "created_by": rule.created_by,
        "created_at": rule.created_at.isoformat() + "Z" if rule.created_at else None,
    }
