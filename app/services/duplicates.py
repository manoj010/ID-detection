"""Find the same document image sent before, even after resizing or re-compression.

Uses a 64-bit difference hash (dHash). Distance 0 = same picture; a few bits differ after
re-saving or scaling. A new photo of the same card usually differs by more, so this catches
recycled files, not re-photographed documents.
"""

from __future__ import annotations

from PIL import Image
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Check


def iso(dt) -> str | None:
    return dt.isoformat() + "Z" if dt else None


def dhash(image: Image.Image) -> str:
    small = image.convert("L").resize((9, 8), Image.LANCZOS)
    px = list(small.tobytes())
    bits = 0
    for row in range(8):
        for col in range(8):
            bits = (bits << 1) | (px[row * 9 + col] > px[row * 9 + col + 1])
    return f"{bits:016x}"


def distance(a: str, b: str) -> int:
    return bin(int(a, 16) ^ int(b, 16)).count("1")


def find(db: Session, *, phash: str, sha256: str, external_ref: str | None, max_distance: int,
         exclude_id: str | None = None, profile_id: str | None = None) -> dict:
    """Earlier checks with the same or a near-identical image.

    A match is 'another customer' when its external_ref differs, or either side has none.
    The same customer re-sending a document is listed but not counted."""
    q = select(Check.id, Check.external_ref, Check.phash, Check.image_sha256, Check.created_at)
    if exclude_id:
        q = q.where(Check.id != exclude_id)
    if profile_id:  # another profile's documents are not visible here
        q = q.where(Check.profile_id == profile_id)
    rows = db.execute(q).all()
    matches = []
    for cid, ref, ph, sha, created in rows:
        exact = sha == sha256
        dist = 0 if exact else (distance(phash, ph) if ph else 99)
        if dist > max_distance:
            continue
        other = not (external_ref and ref and ref == external_ref)
        matches.append({"check_id": cid, "external_ref": ref, "distance": dist, "exact": exact,
                        "other_customer": other, "created_at": iso(created)})
    matches.sort(key=lambda m: (m["distance"], m["created_at"] or ""))
    return {"matches": matches[:20], "other_customers": sum(m["other_customer"] for m in matches)}
