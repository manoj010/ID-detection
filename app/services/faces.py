"""Stage 3, step 1: the photo on the document.

Finds the document photo (the largest face), keeps its embedding and a crop for later
face comparison, and on cards that print a ghost photo checks that the two match.
"""

from __future__ import annotations

import hashlib
import io
import logging
from datetime import datetime
from pathlib import Path

import numpy as np
from PIL import Image

from app.config import get_settings
from app.engines.face import DetectedFace, similarity

log = logging.getLogger(__name__)

# Document sides that carry the holder's photo
# A plain photo of the person (no document around it): only the face is checked
PHOTO_ONLY_TYPES = {"selfie", "passport_photo"}
PHOTO_TYPES = {"citizenship_front", "national_id_front", "passport", "drivers_license_front"} | PHOTO_ONLY_TYPES
# Types that also print a small second (ghost) photo of the holder
GHOST_TYPES = {"national_id_front", "passport"}
MIN_FACE_PX = 40


def _issue(code: str, severity: str, detail: str) -> dict:
    return {"code": code, "severity": severity, "detail": detail}


def _box(face: DetectedFace) -> dict:
    return {"bbox": [round(v, 1) for v in face.bbox], "score": round(face.score, 3),
            "width": round(face.width)}


def save_crop(image: Image.Image, face: DetectedFace) -> str:
    """Save the face with a margin as JPEG under storage/faces/<yyyy>/<mm>/. Returns the relative path."""
    x1, y1, x2, y2 = face.bbox
    mx, my = (x2 - x1) * 0.25, (y2 - y1) * 0.25
    box = (max(0, int(x1 - mx)), max(0, int(y1 - my)),
           min(image.width, int(x2 + mx)), min(image.height, int(y2 + my)))
    buf = io.BytesIO()
    image.crop(box).convert("RGB").save(buf, "JPEG", quality=90)
    data = buf.getvalue()
    rel = Path("faces") / datetime.now().strftime("%Y/%m") / f"{hashlib.sha256(data).hexdigest()[:32]}.jpg"
    dest = get_settings().storage_dir / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not dest.exists():
        dest.write_bytes(data)
    return rel.as_posix()


def to_blob(embedding: np.ndarray) -> bytes:
    return np.asarray(embedding, dtype=np.float32).tobytes()


def from_blob(blob: bytes | None) -> np.ndarray | None:
    return np.frombuffer(blob, dtype=np.float32) if blob else None


def analyze(engine, image: Image.Image, doc_type: str | None, s=None) -> tuple[dict, bytes | None, str | None]:
    """Return (rules.face, embedding blob, crop path). Never raises: a failure is reported in rules.face."""
    s = s or get_settings()
    expected = doc_type in PHOTO_TYPES if doc_type else None
    result: dict = {"status": "not_found", "expects_photo": expected, "faces_found": 0,
                    "photo": None, "ghost": None, "issues": []}
    try:
        faces = engine.detect(image)
    except Exception as exc:
        log.warning("Face engine failed: %s", exc)
        result.update(status="unavailable", error=str(exc))
        result["issues"].append(_issue("face_unavailable", "note", "The face engine did not run."))
        return result, None, None

    result["faces_found"] = len(faces)
    if not faces:
        if expected:
            only = doc_type in PHOTO_ONLY_TYPES
            result["issues"].append(_issue("face_not_found", "warn" if only else "note",
                                           "No face was found in this photo." if only
                                           else "No face was found, but this document type carries a photo."))
        return result, None, None

    photo = faces[0]
    crop = save_crop(image, photo)
    result["status"] = "found"
    result["photo"] = _box(photo)
    if photo.width < MIN_FACE_PX:
        result["issues"].append(_issue("face_too_small", "note",
                                       f"The photo is {round(photo.width)} px wide; comparisons will be weak."))

    if len(faces) > 1 and doc_type in PHOTO_ONLY_TYPES:
        result["issues"].append(_issue("several_faces", "note",
                                       f"{len(faces)} faces in this photo; the largest one is used."))
    elif len(faces) > 1:
        ghost = faces[1]
        sim = similarity(photo.embedding, ghost.embedding)
        checked = doc_type in GHOST_TYPES
        match = sim >= s.face_ghost_min_similarity
        result["ghost"] = {**_box(ghost), "similarity": round(sim, 3), "match": match, "checked": checked}
        if checked and not match:
            result["issues"].append(_issue(
                "ghost_photo_mismatch", "warn",
                f"The small ghost photo does not match the main photo (similarity {sim:.2f}); "
                "the main photo may have been replaced."))
    return result, to_blob(photo.embedding), crop
