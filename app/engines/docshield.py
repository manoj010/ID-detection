"""DocShield: the docshield-7b vision LLM on an OpenAI-compatible server (LM Studio).

Server-side port of docshield-checker/src/api.js: same prompt, JSON schema,
normalisation and loose fallback parsing.
"""

from __future__ import annotations

import base64
import io
import json
import re
import threading
import time
from datetime import datetime, timezone

import httpx
from PIL import Image

from app.config import Settings
from app.rules.nepali_digits import PROMPT_DIGIT_GUIDE, to_english_digits

SYSTEM_PROMPT = (
    "You are DocShield, an image forensics expert. Analyze the image for authenticity: "
    "AI generation, photo editing, splicing, manipulation or document forgery. Respond in English only."
)

NEPAL_CONTEXT = (
    "The document is expected to be a Nepali identity document. Text may be in Nepali (Devanagari) and English. "
    "Dates may be in Bikram Sambat (B.S.), which runs about 56-57 years ahead of A.D. "
    f"{PROMPT_DIGIT_GUIDE} "
    "Signs of forgery to look for: a photo whose edges, lighting, focus or resolution differ from the card around it; "
    "text or digits whose font, ink, size, spacing or alignment differ from neighbouring text; "
    "stamps, seals or signatures that look pasted, duplicated, too clean, or cut off unnaturally; "
    "a picture of a screen or a printout instead of the original document; "
    "and visible editing artefacts such as blur patches, halos or repeated texture. "
    "Customers photograph the physical card with a phone: glare, slight blur, shadows, perspective and "
    "background around the card are normal and are NOT signs of forgery by themselves."
)

DOC_GUIDANCE = {
    "citizenship": (
        "This should be a Nepali citizenship certificate (नागरिकताको प्रमाणपत्र), issued by a District "
        "Administration Office. Many are old paper documents: folds, fading, stains, handwriting, uneven typing "
        "and worn lamination are normal on genuine certificates and are NOT signs of forgery by themselves."
    ),
    "national_id": (
        "This should be a Nepal National Identity Card (राष्ट्रिय परिचयपत्र), a printed plastic card with a chip "
        "and a National Identity Number. Text on a genuine card is uniformly printed. It has no machine-readable "
        "(MRZ) lines and prints no parents' names: their absence is NOT a sign of forgery."
    ),
    "passport": (
        "This should be the data page of a Nepali passport. Copy the two machine-readable lines at the bottom "
        "character by character exactly as printed, including every '<'. Do not correct or complete them."
    ),
    "drivers_license": (
        "This should be a Nepali driving licence card issued by the Department of Transport Management."
    ),
}

CLASSIFY_TYPES = [
    "citizenship_front", "citizenship_back", "national_id_front", "national_id_back", "passport",
    "drivers_license_front", "drivers_license_back", "selfie", "passport_photo", "other",
]
CLASSIFY_SCHEMA = {
    "type": "object",
    "properties": {
        "doc_type": {"type": "string", "enum": CLASSIFY_TYPES},
        "confidence": {"type": "number"},
        "evidence": {"type": "string"},
    },
    "required": ["doc_type", "confidence", "evidence"],
    "additionalProperties": False,
}
CLASSIFY_PROMPT = (
    "What does this image show? Pick exactly one doc_type:\n"
    "- citizenship_front / citizenship_back: a Nepali citizenship certificate (नागरिकताको प्रमाणपत्र), a paper "
    "or card issued by a District Administration Office. Front = the side with the holder's name, birth place "
    "and numbers; back = the reverse side.\n"
    "- national_id_front / national_id_back: a Nepal National Identity Card (राष्ट्रिय परिचयपत्र), a plastic card. "
    "Front = holder photo, National Identity Number, name, date of birth; back = address, QR code, card access number.\n"
    "- passport: the data page of a passport, with the machine-readable lines at the bottom.\n"
    "- drivers_license_front / drivers_license_back: a driving licence card.\n"
    "- selfie: a person photographing their own face, no document in view.\n"
    "- passport_photo: a plain head-and-shoulders portrait of one person on a plain background, no document in view.\n"
    "- other: anything else, or not clear enough to tell.\n"
    "Read the printed words on the document to decide. confidence is a whole number from 0 to 100 (for example 90): how sure you are of this exact "
    "choice, including the side. evidence: one short sentence naming the words or features you used. "
    "Return JSON with doc_type, confidence and evidence."
)

FIELD_KEYS = [
    "document_kind", "full_name_en", "full_name_np", "date_of_birth_ad", "date_of_birth_bs",
    "document_number", "issue_date_ad", "issue_date_bs", "expiry_date_ad", "issuing_authority",
    "gender", "nationality", "father_name", "mother_name", "citizenship_number",
    "grandfather_name", "birth_place", "foreign_passport_number",
]


# What each side prints, so fields are read from the right place and left empty when absent
SIDE_GUIDANCE = {
    "national_id_front": (
        "The front prints the holder's photo, a small grey ghost photo of the same person, a chip, the National "
        "Identity Number (NIN), the name (some cards print surname and given name separately: full_name_en is "
        "given name followed by surname), BOTH dates of birth side by side — the B.S. date in Devanagari next to "
        "'जन्म मिति' (put in date_of_birth_bs) AND the A.D. date in English next to 'DATE OF BIRTH' (put in "
        "date_of_birth_ad; always read both when both are printed), sex ('SEX' into gender), and the date of issue "
        "next to 'DATE OF ISSUE' in A.D. (put in issue_date_ad; it does NOT print a B.S. issue date, so leave "
        "issue_date_bs empty). A printed photo, ghost photo, chip and printed signature are normal. It does NOT "
        "print father's, mother's or grandfather's names, birth place, or MRZ lines — never expect them or treat "
        "other fields (like sex or date of birth) as missing parent names. document_number is the NIN."
    ),
    "national_id_back": (
        "The back prints the permanent address, citizenship type (e.g. वंशज), the citizenship certificate number "
        "(नागरिकता नं. / CC NUMBER), the issuing officer's signature, a QR code and a card access number (CAN). "
        "It does NOT print the holder's name, parents' names, date of birth or sex: leave those fields empty and "
        "never copy the address into a name field. citizenship_number is the CC NUMBER, not the CAN."
    ),
}


# Fields a document never prints. The model fills them anyway (a "father's name" made from the surname).
_NEVER_ON_NATIONAL_ID = ("father_name", "mother_name", "grandfather_name", "birth_place", "foreign_passport_number",
                         "mrz_lines")
NOT_PRINTED = {
    "national_id": _NEVER_ON_NATIONAL_ID,
    "national_id_front": (*_NEVER_ON_NATIONAL_ID, "issue_date_bs"),
    "national_id_back": (*_NEVER_ON_NATIONAL_ID, "full_name_en", "full_name_np", "date_of_birth_ad",
                         "date_of_birth_bs", "gender", "issue_date_ad", "issue_date_bs"),
}


def _is_citizenship_reading(fields: dict | None) -> bool:
    kind = str((fields or {}).get("document_kind") or "").lower()
    return ("citizenship" in kind and "national" not in kind) or "नागरिकताको" in kind


def _is_national_id_reading(fields: dict | None) -> bool:
    kind = str((fields or {}).get("document_kind") or "").lower()
    return any(w in kind for w in ("national id", "national identity", "राष्ट्रिय परिचय"))


def _unprinted_type(fields: dict | None, doc_type: str | None) -> str:
    # the type can be guessed wrong: a reading that says it is a citizenship certificate keeps its fields
    if _is_citizenship_reading(fields):
        return ""
    if doc_type in NOT_PRINTED:
        return doc_type
    if not doc_type and _is_national_id_reading(fields):
        return "national_id"
    return ""


def drop_unprinted(fields: dict | None, doc_type: str | None) -> None:
    """Empty, in place, the fields this kind of document does not print."""
    eff = _unprinted_type(fields, doc_type)
    if fields and eff:
        fields.update({k: [] if k == "mrz_lines" else "" for k in NOT_PRINTED[eff] if k in fields})


_UNPRINTED_NID_CLAIM = re.compile(
    r"\b(?:father(?:'s)?|mother(?:'s)?|grandfather(?:'s)?|parents?'?|ancestors?'?|"
    r"birth\s*place|foreign\s+passport|mrz|machine[- ]readable)\b",
    re.I,
)


def drop_unprinted_claims(result: dict | None, doc_type: str | None) -> None:
    """Remove unprinted fields and any regions/indicators hallucinated about them."""
    if not isinstance(result, dict):
        return
    fields = result.get("fields")
    drop_unprinted(fields, doc_type)
    if not _unprinted_type(fields, doc_type):
        return
    for key in ("real_indicators", "fake_indicators"):
        if isinstance(result.get(key), list):
            result[key] = [x for x in result[key] if not _UNPRINTED_NID_CLAIM.search(str(x))]
    for key in ("regions", "suspicious_regions"):
        if isinstance(result.get(key), list):
            result[key] = [
                r for r in result[key]
                if not isinstance(r, dict)
                or not _UNPRINTED_NID_CLAIM.search(f"{r.get('label', '')} {r.get('reason', '')}")
            ]
    if result.get("summary"):
        sentences = re.split(r"(?<=[.!?])(?<!B\.S\.)(?<!A\.D\.)\s+", str(result["summary"]))
        result["summary"] = " ".join(s for s in sentences if s and not _UNPRINTED_NID_CLAIM.search(s))


def _guidance(doc_type: str | None) -> str:
    if not doc_type:
        return ""
    base = next((g for k, g in DOC_GUIDANCE.items() if doc_type.startswith(k)), "")
    side = " You are looking at the BACK of the card." if doc_type.endswith("_back") else (
        " You are looking at the FRONT of the card." if doc_type.endswith("_front") else "")
    return " ".join(x for x in (base + side, SIDE_GUIDANCE.get(doc_type, "")) if x).strip()


# The description of the `fields` answer, shared with the text reader (app/engines/ocr.py)
NAME_KEYS = ("full_name_en", "full_name_np", "father_name", "mother_name", "grandfather_name")

def fields_prompt(doc_type: str | None = None) -> str:
    """Field extraction prompt, omitting fields that `doc_type` never prints."""
    hidden = set(NOT_PRINTED.get(doc_type or "", ()))
    parts = [
        "fields: the values printed on the document, copied exactly. Use an empty string for anything "
        "not visible; never guess. Write both A.D. and B.S. dates as YYYY-MM-DD. Date limits: month MM MUST be "
        "01 to 12 (a month above 12 like 19 is impossible — in Devanagari ११=11, १२=12, १०=10); day DD MUST be "
        "01 to 31 for A.D. and 01 to 32 for B.S. Do not convert between calendars: when BOTH a B.S. date and an "
        "A.D. date are printed on the card, copy BOTH into their _bs and _ad fields (a B.S. year is ~56-57 years "
        "ahead of the A.D. year). Leave _ad empty only if no A.D. date is printed. For Devanagari numbers (like "
        "B.S. dates or ID numbers), copy the exact Devanagari Unicode digits (०१२३४५६७८९) or convert using "
        "०=0, १=1, २=2, ३=3, ४=4, ५=5, ६=6, ७=7, ८=8, ९=9 (never output letters like 'd' for ८). "
        "document_kind says what the document is (for example 'Nepal citizenship certificate, front')."
    ]
    if not hidden.issuperset({"father_name", "mother_name"}):
        parts.append(
            "father_name and mother_name are the parents' names "
            "as printed (in English if printed in both scripts). A name line that is blank, dashes or zeros "
            "(for example 0000000000) means the name is not printed: leave it empty, and never copy a name from "
            "another person's line (the grandfather's) or make one up."
        )
    parts.append(
        "citizenship_number is the citizenship certificate "
        "number (नागरिकता प्रमाणपत्र नं.) if printed: on a citizenship certificate it is the document number; "
        "a National ID or licence may also print it."
    )
    extra = [k for k in ("grandfather_name", "birth_place", "foreign_passport_number") if k not in hidden]
    if extra:
        parts.append(", ".join(extra) + " are copied as printed.")
    other_eg = "a card access number" if "father_name" in hidden else "the parents' or ancestors' citizenship numbers"
    parts.append(
        f"other_numbers lists every other number or ID printed that is not in a field above "
        f"(for example {other_eg}), exactly as printed, zeros included."
    )
    if "mrz_lines" not in hidden:
        parts.append(
            "mrz_lines lists the machine-readable lines "
            "(lines of capitals, digits and '<'), exactly as printed, or an empty list if there are none."
        )
    return " ".join(parts)


FIELDS_PROMPT = fields_prompt()


def _rules_block(instructions: list[dict] | None) -> str:
    """The admin-set prompt rules (app.services.instructions), numbered."""
    items = [str(i.get("text") if isinstance(i, dict) else i).strip() for i in instructions or []]
    items = [t for t in items if t]
    if not items:
        return ""
    lines = "\n".join(f"{n}. {t}" for n, t in enumerate(items, 1))
    return (
        "\n\nChecklist for this document. Report a rule as broken only if you can point to the exact text or "
        "area that breaks it, and quote that in fake_indicators. If you are not sure, the rule is NOT broken. "
        "A genuine card that breaks none of these is judged on the image evidence as usual; a clear break means "
        f"the verdict is \"fake\":\n{lines}"
    )


def fields_schema(doc_type: str | None = None) -> dict:
    """JSON schema for `fields`, omitting unprinted fields for known document types."""
    hidden = set(NOT_PRINTED.get(doc_type or "", ()))
    props = {k: {"type": "string"} for k in FIELD_KEYS if k not in hidden}
    if "mrz_lines" not in hidden:
        props["mrz_lines"] = {"type": "array", "items": {"type": "string"}}
    props["other_numbers"] = {"type": "array", "items": {"type": "string"}}
    return {"type": "object", "properties": props, "required": list(props)}


def analyze_schema(doc_type: str | None = None) -> dict:
    return {
        "type": "object",
        "properties": {
            "verdict": {"type": "string", "enum": ["real", "fake"]},
            "confidence": {"type": "number"},
            "summary": {"type": "string"},
            "real_indicators": {"type": "array", "items": {"type": "string"}},
            "fake_indicators": {"type": "array", "items": {"type": "string"}},
            "suspicious_regions": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "label": {"type": "string"},
                        "reason": {"type": "string"},
                        "x1": {"type": "number"},
                        "y1": {"type": "number"},
                        "x2": {"type": "number"},
                        "y2": {"type": "number"},
                    },
                    "required": ["label", "reason", "x1", "y1", "x2", "y2"],
                },
            },
            "fields": fields_schema(doc_type),
        },
        "required": ["verdict", "confidence", "summary", "real_indicators", "fake_indicators", "suspicious_regions", "fields"],
    }


def _user_prompt(w: int, h: int, doc_type: str | None = None, instructions: list[dict] | None = None) -> str:
    guidance = _guidance(doc_type)
    return (
        f"{NEPAL_CONTEXT} {guidance}{_rules_block(instructions)}\n\n"
        f"The image is {w}x{h} pixels. Analyze this image. Return JSON with: verdict (\"real\" or \"fake\"), "
        "confidence (a number from 0 to 100, e.g. 85, for how confident you are in the verdict), summary (2-3 sentences), "
        "real_indicators (list of reasons it looks real), fake_indicators (list of reasons it looks fake), "
        "suspicious_regions (the specific areas that look fake or manipulated; each with label, reason, and bounding box "
        "x1, y1, x2, y2 in PIXEL coordinates of the image). Use an empty list if no area looks fake. "
        "Separate code converts and compares B.S. and A.D. dates: do not say in the summary or the indicators "
        "whether they match. "
        "Also return " + fields_prompt(doc_type)
    )


SCHEMA = analyze_schema()


_DIGIT_FIELDS = (
    "date_of_birth_ad", "date_of_birth_bs", "issue_date_ad", "issue_date_bs",
    "expiry_date_ad", "document_number", "citizenship_number", "foreign_passport_number",
)


def normalize_fields(obj) -> dict:
    obj = obj if isinstance(obj, dict) else {}
    out = {k: str(obj.get(k) or "").strip() for k in FIELD_KEYS}
    for key in _DIGIT_FIELDS:
        if out.get(key):
            out[key] = to_english_digits(out[key])
    for key in NAME_KEYS:  # a "name" with no letters is a placeholder (0000000000, ---), not a name
        if out.get(key) and not any(ch.isalpha() for ch in out[key]):
            out[key] = ""
    for key in ("mrz_lines", "other_numbers"):
        lines = obj.get(key)
        out[key] = [to_english_digits(str(x)) for x in lines] if isinstance(lines, list) else []
    return out

MAX_SIDE = 1280


class DocShieldError(RuntimeError):
    pass


def prepare_image(content: bytes, mime: str, img: Image.Image) -> tuple[str, int, int]:
    """Data URL plus the size the model sees. Large images are scaled down (lossless PNG)
    so the pixel boxes the model returns refer to the image it actually saw."""
    w, h = img.size
    scale = min(1.0, MAX_SIDE / max(w, h))
    if scale == 1.0:
        return f"data:{mime};base64,{base64.b64encode(content).decode()}", w, h
    cw, ch = round(w * scale), round(h * scale)
    buf = io.BytesIO()
    img.resize((cw, ch), Image.LANCZOS).save(buf, format="PNG")
    return f"data:image/png;base64,{base64.b64encode(buf.getvalue()).decode()}", cw, ch


def _num(v) -> float | None:
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return f if f == f and f not in (float("inf"), float("-inf")) else None


def normalize_regions(items, w: int, h: int) -> list[dict]:
    """Pixel boxes -> percentages of the image (0-100), clamped. Accepts 0-1 fractions too."""
    if not isinstance(items, list) or not w or not h:
        return []
    boxes = [(r, [_num(r.get(k)) for k in ("x1", "y1", "x2", "y2")]) for r in items if isinstance(r, dict)]
    fractional = bool(boxes) and all(v is not None and 0 <= v <= 1 for _, b in boxes for v in b)
    sx, sy = (100, 100) if fractional else (100 / w, 100 / h)
    clamp = lambda v: max(0.0, min(100.0, v))  # noqa: E731
    out = []
    for r, (x1, y1, x2, y2) in boxes:
        if None in (x1, y1, x2, y2):
            continue
        left, right = clamp(min(x1, x2) * sx), clamp(max(x1, x2) * sx)
        top, bottom = clamp(min(y1, y2) * sy), clamp(max(y1, y2) * sy)
        if right - left < 0.5 or bottom - top < 0.5:
            continue
        out.append({
            "label": r.get("label") or "Suspicious area",
            "reason": r.get("reason") or "",
            "left": round(left, 2), "top": round(top, 2),
            "width": round(right - left, 2), "height": round(bottom - top, 2),
        })
    return out


# The model states that B.S. and A.D. dates agree (or not) without converting them, so such claims are dropped;
# app.rules.fields.date_pairs does the real comparison. A line about how the text looks is kept.
_BS = re.compile(r"\bB\.?S\b|Bikram", re.I)
_CLAIM = re.compile(r"discrepan|differ|conflict|convers|convert|consisten|inconsisten|match|agree|correspond|equivalen|same day|accura|years? ahead", re.I)
_VISUAL = re.compile(r"font|\bink\b|align|spacing|\bsize|sharp|blur|colou?r|paste|overwrit|edited", re.I)


def _date_claim(text: str) -> bool:
    return bool(_BS.search(text) and _CLAIM.search(text) and not _VISUAL.search(text))


# a complaint the model also listed as a reason the document looks real
_COMPLAINT = re.compile(r"^\W*(incorrect|inconsisten|incongru|lack|missing|discrepan|mismatch|absen|suspicious|irregular|invalid)", re.I)
# broken JSON/dict fragments the 7B model occasionally leaks into indicator arrays
_LEAKED_KEY = re.compile(
    r"""^\s*['"]?(?:verdict|confidence|summary|real_indicators|fake_indicators|suspicious_regions|fields|"""
    r"""document_kind|full_name(?:_\w+)?|date_of_birth(?:_\w+)?|issue_date(?:_\w+)?|expiry_date(?:_\w+)?|"""
    r"""document_number|issuing_authority|gender|nationality|father_name(?:_\w+)?|mother_name(?:_\w+)?|"""
    r"""grandfather_name(?:_\w+)?|citizenship_number|birth_place|foreign_passport_number|mrz_lines|"""
    r"""other_numbers|object\s*\)+)['"]?\s*[:=]""",
    re.I,
)


def _junk_indicator(text: str) -> bool:
    return not any(ch.isalpha() for ch in text) or bool(_LEAKED_KEY.search(text))


def normalize(obj: dict) -> dict:
    c = _num(obj.get("confidence"))
    if c is not None and 0 < c <= 1:
        c *= 100
    lst = lambda k: obj.get(k) if isinstance(obj.get(k), list) else []  # noqa: E731
    verdict = "fake" if "fake" in str(obj.get("verdict", "")).lower() else "real"
    real = [str(x) for x in lst("real_indicators")]
    fake = [str(x) for x in lst("fake_indicators")]
    # The model sometimes files its reasons under the wrong heading: a "fake" verdict whose only reasons are
    # under "looks real" (or the reverse). Put them under the heading that matches the verdict and say so.
    swapped = (verdict == "fake" and not fake and bool(real)) or (verdict == "real" and not real and bool(fake))
    if swapped:
        real, fake = fake, real
    real, fake = ([x for x in items if not _date_claim(x) and not _junk_indicator(x)] for items in (real, fake))
    if verdict == "fake":
        real = [x for x in real if not _COMPLAINT.search(x)]
    # split into sentences without breaking "B.S. " or "A.D. "
    sentences = re.split(r"(?<=[.!?])(?<!B\.S\.)(?<!A\.D\.)\s+", str(obj.get("summary") or ""))
    return {
        "verdict": verdict,
        "confidence": None if c is None else round(max(0.0, min(100.0, c)), 1),
        "summary": " ".join(x for x in sentences if not _date_claim(x)),
        "real_indicators": real,
        "fake_indicators": fake,
        "reasons_swapped": swapped,
        "suspicious_regions": lst("suspicious_regions"),
        "fields": normalize_fields(obj.get("fields")),
    }


def parse_loose(text: str) -> dict:
    """Pull a result out of free-form text when structured output is off or ignored."""
    m = re.search(r"\{[\s\S]*\}", text)
    if m:
        try:
            return normalize(json.loads(m.group(0)))
        except (ValueError, AttributeError):
            pass
    pct = re.search(r"(\d{1,3}(?:\.\d+)?)\s*%", text)
    dec = re.search(r"confidence[^0-9]{0,20}(0?\.\d+)", text, re.I)
    conf = float(pct.group(1)) if pct else float(dec.group(1)) * 100 if dec else None
    fake = re.search(r"(ai[- ]generated|fake|manipulated|forged|synthetic|edited)", text, re.I)
    return {
        "verdict": "fake" if fake else "real", "confidence": conf, "summary": "",
        "real_indicators": [], "fake_indicators": [], "suspicious_regions": [], "fields": normalize_fields(None),
        "loose": True,
    }


def _now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


class DocShieldClient:
    def __init__(self, settings: Settings, transport: httpx.BaseTransport | None = None):
        self.s = settings
        self.transport = transport
        # What happened on real checks, and the cached result of the last test request
        self.last_ok_at: str | None = None
        self.last_error: str | None = None
        self.last_error_at: str | None = None
        self._probe: dict | None = None
        self._probe_time = 0.0
        self._probe_lock = threading.Lock()

    @property
    def configured(self) -> bool:
        return self.s.docshield_enabled and bool(self.s.docshield_base_url.strip())

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json", "ngrok-skip-browser-warning": "1"}
        if self.s.docshield_api_key.strip():
            scheme = f"{self.s.docshield_auth_scheme} " if self.s.docshield_auth_scheme else ""
            h[self.s.docshield_auth_header or "Authorization"] = scheme + self.s.docshield_api_key.strip()
        return h

    def _client(self, timeout: float) -> httpx.Client:
        return httpx.Client(
            base_url=self.s.docshield_base_url.strip().rstrip("/"),
            headers=self._headers(), timeout=timeout, transport=self.transport,
        )

    def ping(self) -> bool:
        if not self.configured:
            return False
        try:
            with self._client(5) as c:
                return c.get("/v1/models").status_code == 200
        except httpx.HTTPError:
            return False

    def probe(self, force: bool = False) -> dict:
        """Send a tiny real chat request (cached for DOCSHIELD_PROBE_SECONDS). Listing models is not
        enough: the server can list a model that is not loaded and still fail every check."""
        if not self.configured:
            return {"ok": False, "error": "not configured", "at": None, "latency_ms": None}
        with self._probe_lock:
            if not force and self._probe and time.monotonic() - self._probe_time < self.s.docshield_probe_seconds:
                return self._probe
            started = time.monotonic()
            body = {"model": self.s.docshield_model, "max_tokens": 2, "temperature": 0,
                    "messages": [{"role": "user", "content": "Reply with OK."}]}
            try:
                with self._client(30) as c:
                    res = c.post("/v1/chat/completions", json=body)
                ok = res.status_code == 200 and bool(res.json().get("choices"))
                error = None if ok else f"HTTP {res.status_code}: {res.text[:200]}"
            except (httpx.HTTPError, ValueError) as exc:
                ok, error = False, str(exc)[:200]
            self._probe = {"ok": ok, "error": error, "at": _now(),
                           "latency_ms": int((time.monotonic() - started) * 1000)}
            self._probe_time = time.monotonic()
            return self._probe

    def forget_probe(self) -> None:
        """The settings changed: the cached test result no longer applies."""
        with self._probe_lock:
            self._probe, self._probe_time = None, 0.0

    def health(self) -> dict:
        probe = self.probe()
        return {"configured": self.configured, "working": probe["ok"], "probe": probe,
                "last_ok_at": self.last_ok_at, "last_error": self.last_error, "last_error_at": self.last_error_at}

    def _chat(self, body: dict) -> str:
        """One chat request; the text of the answer, or a DocShieldError that says what is wrong."""
        try:
            with self._client(self.s.docshield_timeout) as c:
                res = c.post("/v1/chat/completions", json=body)
        except httpx.ReadTimeout as exc:  # it was reached, and was still writing the answer
            raise DocShieldError(
                f"The text check server did not finish within {self.s.docshield_timeout:g} seconds. It is running too "
                "slowly: raise the timeout in Settings, or speed up the model server.") from exc
        except httpx.HTTPError as exc:
            raise DocShieldError(f"Could not reach the text check server: {exc}") from exc
        if res.status_code >= 400:
            if "html" in res.headers.get("content-type", ""):
                raise DocShieldError(
                    f"The text check server is offline (HTTP {res.status_code} with a web page; "
                    "check that LM Studio and the tunnel are running)."
                )
            if res.status_code in (401, 403):
                raise DocShieldError(
                    f"The text check server refused the request (HTTP {res.status_code}): it needs an API key. "
                    "Set the API key in Settings to the LM Studio API token (or turn off authentication in "
                    f"LM Studio's server settings). Server said: {res.text[:200]}"
                )
            raise DocShieldError(f"The text check server returned {res.status_code}: {res.text[:300]}")
        try:
            raw = res.json()["choices"][0]["message"]["content"] or ""
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            raise DocShieldError(f"The text check returned an unexpected response: {res.text[:200]}") from exc
        if not raw:
            raise DocShieldError("The text check returned an empty answer.")
        return raw

    def classify(self, content: bytes, mime: str, img: Image.Image) -> dict:
        """Which document is this, and which side? A short question, so it is much quicker than a full check."""
        try:
            result = self._classify(content, mime, img)
        except Exception as exc:
            self.last_error, self.last_error_at = str(exc)[:300], _now()
            raise
        self.last_ok_at = _now()
        return result

    def _classify(self, content: bytes, mime: str, img: Image.Image) -> dict:
        if not self.configured:
            raise DocShieldError("The text check is not set up (no server URL in Settings).")
        data_url, _, _ = prepare_image(content, mime, img)
        body = {
            "model": self.s.docshield_model,
            "temperature": 0,
            "max_tokens": 250,
            "messages": [
                {"role": "system", "content": "You identify what kind of document or photo an image shows. Respond in English only."},
                {"role": "user", "content": [
                    {"type": "text", "text": CLASSIFY_PROMPT},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ]},
            ],
        }
        if self.s.docshield_structured:
            body["response_format"] = {"type": "json_schema",
                                       "json_schema": {"name": "document_type", "strict": True, "schema": CLASSIFY_SCHEMA}}
        raw = self._chat(body)
        try:
            data = json.loads(raw)
        except ValueError:
            m = re.search(r"\{.*\}", raw, re.S)
            data = json.loads(m.group(0)) if m else {}
        kind = str(data.get("doc_type") or "").strip().lower()
        try:
            conf = float(data.get("confidence") or 0)
            if 0 < conf <= 1:  # some models answer 0-1 although 0-100 was asked
                conf *= 100
            conf = max(0.0, min(100.0, conf))
        except (TypeError, ValueError):
            conf = 0.0
        return {"doc_type": kind or "other", "confidence": conf, "evidence": str(data.get("evidence") or "")[:300]}

    def analyze(self, content: bytes, mime: str, img: Image.Image, doc_type: str | None = None,
                instructions: list[dict] | None = None) -> dict:
        try:
            result = self._analyze(content, mime, img, doc_type, instructions)
        except Exception as exc:
            self.last_error, self.last_error_at = str(exc)[:300], _now()
            raise
        self.last_ok_at = _now()
        return result

    def _analyze(self, content: bytes, mime: str, img: Image.Image, doc_type: str | None = None,
                 instructions: list[dict] | None = None) -> dict:
        if not self.configured:
            raise DocShieldError("The text check is not set up (no server URL in Settings).")
        data_url, w, h = prepare_image(content, mime, img)
        body = {
            "model": self.s.docshield_model,
            "temperature": self.s.docshield_temperature,
            "messages": [
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": [
                    {"type": "text", "text": _user_prompt(w, h, doc_type, instructions)},
                    {"type": "image_url", "image_url": {"url": data_url}},
                ]},
            ],
        }
        if self.s.docshield_structured:
            body["response_format"] = {
                "type": "json_schema",
                "json_schema": {"name": "image_authenticity", "strict": True, "schema": analyze_schema(doc_type)},
            }
        raw = self._chat(body)
        try:
            result = normalize(json.loads(raw))
        except (ValueError, AttributeError):
            result = parse_loose(raw)
        regions = normalize_regions(result.pop("suspicious_regions"), w, h)
        out = {**result, "regions": regions, "model": self.s.docshield_model, "seen_size": [w, h]}
        drop_unprinted_claims(out, doc_type)
        return out
