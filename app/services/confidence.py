"""Minimum confidence per module. An engine that answers, real or fake, with less confidence than
the bar (default 80%) is not trusted: the check is flagged for a person to look at instead.

Modules (the API keys keep the engine names): docshield = text and content check, docuguard = image
forgery check, face = photo check (how sure the detector is that the photo on the document is a face).
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ConfidenceRule

MODULES = {
    "docshield": "Text and content check (reads the document and judges it)",
    "docuguard": "Image forgery check (looks for editing and tampering)",
    "face": "Photo check (finds the holder's photo)",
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
    unsure: list[str] = []

    def low(module: str, pct: float | None, what: str):
        seen[module] = None if pct is None else round(pct, 1)
        bar = bars[module]
        if pct is None or pct < bar:
            unsure.append(module)
            shown = "no confidence given" if pct is None else f"{pct:.0f}%"
            issues.append({"code": f"low_confidence_{module}", "severity": "warn",
                           "detail": f"{what} is {shown}, below the {bar:g}% needed to trust it."})

    # A "fake" answer that is not sure enough is not trusted either: it goes to a person, not to "fake"
    if "docshield" in bars and docshield and docshield.get("verdict") in ("real", "fake"):
        low("docshield", docshield.get("confidence"), f"The text and content check's confidence that the document is {docshield['verdict']}")
    if "docuguard" in bars and docuguard and docuguard.get("verdict") in ("real", "fake"):
        conf = (docuguard.get("binary") or {}).get("confidence")
        low("docuguard", None if conf is None else conf * 100, f"The image forgery check's confidence that the document is {docuguard['verdict']}")
    if "face" in bars and face and face.get("status") == "found":
        score = (face.get("photo") or {}).get("score")
        low("face", None if score is None else score * 100, "The photo check's confidence that it found the holder's photo")
    return {"issues": issues, "bars": bars, "seen": seen, "low": unsure}
