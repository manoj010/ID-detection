"""Read the QR code printed on a document (the back of a Nepal National ID carries one).

The QR's format is not documented publicly, so its contents are stored as read and only used to
check whether the numbers printed on the card also appear in it. Phone photos of the dense NID
QR are often too soft to decode; a close, sharp photo of the back is needed.
"""

from __future__ import annotations

import logging
import re

import numpy as np
from PIL import Image, ImageOps

from app.rules import identity as id_rules

log = logging.getLogger(__name__)

QR_TYPES = {"national_id_back"}
MAX_TEXT = 4000


def _candidates(image: Image.Image):
    gray = ImageOps.grayscale(image)
    yield gray
    yield ImageOps.autocontrast(gray, cutoff=2)
    if max(gray.size) < 2000:
        yield gray.resize((gray.width * 2, gray.height * 2), Image.LANCZOS)


def read(image: Image.Image, doc_type: str | None, fields: dict | None) -> dict | None:
    """rules.qr, or None when no QR was found on a document that is not expected to have one."""
    expected = doc_type in QR_TYPES
    try:
        import zxingcpp
    except ImportError:
        return {"status": "unavailable", "issues": []} if expected else None

    found = None
    for candidate in _candidates(image):
        try:
            results = [r for r in zxingcpp.read_barcodes(np.asarray(candidate)) if "QR" in str(r.format)]
        except Exception as exc:  # a reader failure must not fail the check
            log.warning("QR reader failed: %s", exc)
            break
        if results:
            found = results[0]
            break

    if found is None:
        if not expected:
            return None
        return {"status": "not_read", "issues": [{
            "code": "qr_not_read", "severity": "note", "field": "qr",
            "detail": "The QR code could not be read; a closer, sharper photo of the back is needed."}]}

    text = found.text or found.bytes.hex()
    digits_in_qr = re.sub(r"\D", "", id_rules.digits(text))
    fields = id_rules.usable(fields or {}, doc_type)
    numbers = {}
    for key in ("citizenship_number", "document_number"):
        n = re.sub(r"\D", "", id_rules.norm_number(fields.get(key)))
        if len(n) >= 5:
            numbers[key] = n in digits_in_qr
    issues = [{"code": "qr_number_not_found", "severity": "note", "field": f"qr:{k}",
               "detail": f"The {k.replace('_', ' ')} printed on the card does not appear in its QR code."}
              for k, ok in numbers.items() if not ok]
    return {"status": "decoded", "format": str(found.format).split(".")[-1], "text": text[:MAX_TEXT],
            "length": len(found.bytes), "numbers_in_qr": numbers, "issues": issues}


def contains_number(qr: dict | None, value) -> bool | None:
    """Whether a printed number appears in a decoded QR; None when there is nothing to compare."""
    n = re.sub(r"\D", "", id_rules.norm_number(value))
    if not qr or qr.get("status") != "decoded" or len(n) < 5:
        return None
    return n in re.sub(r"\D", "", id_rules.digits(qr.get("text", "")))
