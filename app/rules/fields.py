"""Consistency checks on the fields read from the document. No training needed.

Each issue has a severity:
  fail  evidence of tampering            -> verdict suspected_fake
  warn  needs a person to look           -> verdict inconclusive (if nothing else is wrong)
  note  shown to staff, does not flag
"""

from __future__ import annotations

import re
from datetime import date

from app.rules import mrz as mrz_rules
from app.rules.bs_calendar import bs_text_to_ad

CITIZENSHIP_TYPES = ("citizenship", "citizenship_front", "citizenship_back")


def _date(v) -> date | None:
    try:
        return date.fromisoformat(str(v).strip()[:10]) if v else None
    except ValueError:
        return None


def resolved_date(fields: dict, base: str) -> date | None:
    """The date of `base` (date_of_birth, issue_date): the printed A.D. date, else the B.S. date converted."""
    return _date(fields.get(f"{base}_ad")) or bs_text_to_ad(fields.get(f"{base}_bs"))


def date_pairs(fields: dict) -> list[dict]:
    """Each date read in both calendars, with the B.S. one converted by code. `match` is None if it cannot be."""
    out = []
    for base in ("date_of_birth", "issue_date"):
        bs, ad = str(fields.get(f"{base}_bs") or "").strip(), _date(fields.get(f"{base}_ad"))
        if bs and ad:
            converted = bs_text_to_ad(bs)
            out.append({"field": base, "bs": bs, "ad": ad.isoformat(),
                        "bs_as_ad": converted and converted.isoformat(),
                        "match": None if converted is None else converted == ad})
    return out


def _alnum(v) -> str:
    return re.sub(r"[^A-Z0-9]", "", str(v or "").upper())


def _years_between(a: date, b: date) -> int:
    return b.year - a.year - ((b.month, b.day) < (a.month, a.day))


def check(fields: dict | None, doc_type: str | None, today: date | None = None) -> dict:
    today = today or date.today()
    fields = fields or {}
    issues: list[dict] = []

    def add(code: str, severity: str, detail: str):
        issues.append({"code": code, "severity": severity, "detail": detail})

    # Passport / ID machine-readable zone
    mrz = mrz_rules.validate(fields.get("mrz_lines") or [])
    if mrz["status"] == "fail":
        add("mrz_checksum_failed", "fail", "Check digits do not match: " + ", ".join(mrz["failed"]) + ".")
    elif mrz["status"] == "unreadable":
        add("mrz_unreadable", "note", mrz["detail"])
    elif mrz["status"] == "not_found" and (doc_type or "").startswith("passport"):
        add("mrz_not_read", "note", "The passport's machine-readable lines could not be read.")

    parsed = mrz.get("parsed") or {}
    if mrz["status"] in ("pass", "fail"):
        printed_no, mrz_no = _alnum(fields.get("document_number")), _alnum(parsed.get("document_number"))
        if printed_no and mrz_no and printed_no != mrz_no:
            add("mrz_mismatch", "fail", f"Printed number {printed_no} differs from the MRZ ({mrz_no}).")
        printed_dob, mrz_dob = _date(fields.get("date_of_birth_ad")), _date(parsed.get("birth_date"))
        if printed_dob and mrz_dob and printed_dob != mrz_dob:
            add("mrz_mismatch", "fail", f"Printed birth date {printed_dob} differs from the MRZ ({mrz_dob}).")
        nat = parsed.get("nationality")
        if nat and nat != "NPL":
            add("foreign_document", "note", f"Nationality in the MRZ is {nat}, not NPL.")

    expiry = _date(fields.get("expiry_date_ad")) or _date(parsed.get("expiry_date"))
    if expiry and expiry < today:
        add("document_expired", "warn", f"Expired on {expiry}.")

    dob = resolved_date(fields, "date_of_birth") or _date(parsed.get("birth_date"))
    if dob and (dob > today or _years_between(dob, today) > 120):
        add("implausible_birth_date", "warn", f"Birth date {dob} is not plausible.")

    issued = resolved_date(fields, "issue_date")
    if dob and issued and issued < dob:
        add("issued_before_birth", "fail", f"Issue date {issued} is before the birth date {dob}.")
    # the minimum age at issue is a rule you can change (Rules tab: min_age_at_issue), not fixed here

    return {"issues": issues, "mrz": mrz, "dates": date_pairs(fields)}
