"""Minimum confidence per module. An engine that says "real" with less confidence than the bar
(default 80%) does not make the check likely real: it is flagged for a person to look at.

Modules: docshield (its confidence), docuguard (real/fake model confidence), face (how sure the
detector is that the photo on the document is a face).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ConfidenceRule

MODULES = {
    "docshield": "DocShield confidence in its answer",
    "docuguard": "DocuGuard real/fake model confidence",
    "face": "Face detector confidence for the document photo",
}
DEFAULT_MIN = 80.0


def seed_defaults(db: Session) -> None:
    have = set(db.scalars(select(ConfidenceRule.module)).all())
    for m in MODULES:
        if m not in have:
            db.add(ConfidenceRule(module=m, min_confidence=DEFAULT_MIN, enabled=True))
    db.commit()


def thresholds(db: Session) -> dict[str, float]:
    """{module: minimum percent} for the modules whose bar is switched on."""
    rows = db.scalars(select(ConfidenceRule).where(ConfidenceRule.enabled.is_(True))).all()
    return {r.module: r.min_confidence for r in rows if r.module in MODULES}


def check(bars: dict[str, float], docshield: dict | None, docuguard: dict | None, face: dict | None) -> dict:
    """Issues for engines that answered "real" (or found the photo) below their bar. All are warnings."""
    issues: list[dict] = []
    seen: dict[str, float | None] = {}

    def low(module: str, pct: float | None, what: str):
        seen[module] = None if pct is None else round(pct, 1)
        bar = bars[module]
        if pct is None or pct < bar:
            shown = "no confidence given" if pct is None else f"{pct:.0f}%"
            issues.append({"code": f"low_confidence_{module}", "severity": "warn",
                           "detail": f"{what} is {shown}, below the {bar:g}% needed to trust it."})

    if "docshield" in bars and docshield and docshield.get("verdict") == "real":
        low("docshield", docshield.get("confidence"), "DocShield's confidence that the document is real")
    if "docuguard" in bars and docuguard and docuguard.get("verdict") == "real":
        conf = (docuguard.get("binary") or {}).get("confidence")
        low("docuguard", None if conf is None else conf * 100, "DocuGuard's confidence that the document is real")
    if "face" in bars and face and face.get("status") == "found":
        score = (face.get("photo") or {}).get("score")
        low("face", None if score is None else score * 100, "The face detector's confidence in the document photo")
    return {"issues": issues, "bars": bars, "seen": seen}
