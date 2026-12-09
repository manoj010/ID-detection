"""Which kind of document is this? Used when the sender did not say.

Step 1 (before the checks): DocShield, which reads the card, names the type and side. The answer is
used only when it is sure enough (MIN_CONFIDENCE); otherwise the type stays unknown and the check is
flagged for a person.
Step 2 (after the checks): the text DocShield read is compared with the type that was used. A
machine-readable passport line on a card called "citizenship" is a conflict. A conflict is flagged;
nothing is blocked.
"""

import logging
import re

log = logging.getLogger(__name__)

# Types DocShield may answer with (the same list the check form offers, without "other")
TYPES = [
    "citizenship_front", "citizenship_back",
    "national_id_front", "national_id_back",
    "passport",
    "drivers_license_front", "drivers_license_back",
    "selfie", "passport_photo",
]
PHOTO_TYPES = {"selfie", "passport_photo"}
MIN_CONFIDENCE = 70


def family(doc_type: str | None) -> str | None:
    if not doc_type:
        return None
    if doc_type in PHOTO_TYPES:
        return "photo"
    return re.sub(r"_(front|back)$", "", doc_type)


def side(doc_type: str | None) -> str | None:
    m = re.search(r"_(front|back)$", doc_type or "")
    return m.group(1) if m else None


def detect(classify) -> dict | None:
    """Ask DocShield (classify is a no-argument call). None when it has no answer to give."""
    try:
        answer = classify()
    except Exception as exc:  # the check carries on without a type
        log.warning("Document type detection failed: %s", exc)
        return {"source": "unknown", "error": str(exc)[:200], "type": None, "adopted": False}
    if not answer:
        return None
    kind = answer.get("doc_type")
    conf = float(answer.get("confidence") or 0)
    adopted = kind in TYPES and conf >= MIN_CONFIDENCE
    return {"source": "detected", "type": kind if adopted else None, "guess": kind, "confidence": round(conf),
            "evidence": answer.get("evidence") or "", "adopted": adopted}


def _text_family(fields: dict | None) -> tuple[str | None, str | None, str]:
    """What the printed text says the document is: (family, side, why). Only strong evidence counts."""
    fields = fields or {}
    lines = [str(x) for x in (fields.get("mrz_lines") or []) if x]
    if len([x for x in lines if len(x.replace(" ", "")) >= 28 and "<" in x]) >= 2:
        return "passport", None, "two machine-readable passport lines"
    kind = str(fields.get("document_kind") or "").lower()
    if not kind:
        return None, None, ""
    which = "back" if re.search(r"\bback\b|reverse|पछाडि", kind) else "front" if re.search(r"\bfront\b|अगाडि", kind) else None
    # National ID before citizenship: its back prints a citizenship number
    for fam, words in (
        ("national_id", ("national id", "national identity", "राष्ट्रिय परिचय")),
        ("citizenship", ("citizenship", "नागरिकता")),
        ("passport", ("passport", "राहदानी")),
        ("drivers_license", ("driving licen", "driver's licen", "drivers licen", "driver licen", "सवारी चालक")),
    ):
        if any(w in kind for w in words):
            return fam, which, f"the card says “{fields.get('document_kind')}”"
    return None, None, ""


def crosscheck(used: str | None, source: str, fields: dict | None) -> list[dict]:
    """Issues when the text read from the card disagrees with the type that was used."""
    fam = family(used)
    if not fam or fam == "photo":
        return []
    text_fam, text_side, why = _text_family(fields)
    code = "doc_type_mismatch" if source == "given" else "doc_type_uncertain"
    if text_fam and text_fam != fam:
        return [{"code": code, "severity": "warn",
                 "detail": f"Type used: {used}. The text on the card points to {text_fam} instead: {why}."}]
    if text_fam == fam and text_side and side(used) and text_side != side(used):
        return [{"code": code, "severity": "warn",
                 "detail": f"Type used: {used}. The text on the card says it is the {text_side}: {why}."}]
    return []
