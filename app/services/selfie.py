"""Selfie sessions: a live selfie, alone or compared with an ID. See docs/SELFIE.md.

The frames are judged here (face, head turn, anti-spoofing). The forward frame and the ID then become
ordinary checks, so review, customers, usage and retention treat them like any other.
"""

from __future__ import annotations

import hashlib
import logging
from datetime import date

import numpy as np
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.engines.face import DetectedFace, similarity
from app.models import Check, SelfieSession, User, utcnow
from app.rules import identity as rules
from app.services.faces import MIN_FACE_PX, from_blob

log = logging.getLogger(__name__)

MINUTES = 10
MAX_ATTEMPTS = 3
FRONT_MAX_TURN = 0.12  # head_turn() of a face looking at the camera stays within this
TURNED_MIN_TURN = 0.20  # and reaches this when turned about 20 degrees
SECOND_FACE_AREA = 0.25  # a second face this big, next to the largest, is somebody else in the picture

# what the person is asked to do again
RETRY = {
    "face_not_found": "We could not see your face. Move into the light and fill the oval.",
    "several_faces": "More than one face is in the picture. Make sure only you are in it.",
    "face_too_small": "Come closer to the camera.",
    "not_forward": "Look straight at the camera for the first photo.",
    "not_turned": "Turn your head further to the side shown for the second photo.",
}

_DETAIL = {
    "spoof_suspected": "The selfie may be a photo or a screen, not a person in front of the camera.",
    "frames_differ": "The two selfie frames show different faces.",
    "spoof_not_checked": "The anti-spoofing check did not run.",
    "challenge_not_checked": "The head turn could not be measured.",
    "face_unavailable": "The face engine did not run, so liveness was not checked.",
}


def user_has(user: User | None) -> bool:
    return user is not None and (user.role == "superadmin" or bool(user.selfie_access))


def allowed(db: Session, principal, profile=None) -> bool:
    """The selfie module (standalone selfie checks; a selfie inside ID check needs only the project), for this caller. A project key follows the person who made it (else the project's
    owner); a key that belongs to nobody was made by a superadmin."""
    if principal.is_admin:
        return True
    if principal.user is not None:
        return user_has(db.get(User, principal.user.id))
    uid = principal.key_user_id or (profile or principal.profile).owner_id
    return not uid or user_has(db.get(User, uid))


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def head_turn(face: DetectedFace) -> float | None:
    """How far the head is turned, from the five face points: the nose's distance from the middle of
    the eyes, in eye distances. Positive: the person turned to their own left (in an unmirrored picture
    the nose then moves to the right)."""
    if face.kps is None:
        return None
    left_eye, right_eye, nose = (np.asarray(p, dtype=float) for p in face.kps[:3])
    eyes = right_eye - left_eye
    length = float(eyes @ eyes)
    return float((nose - (left_eye + right_eye) / 2) @ eyes / length) if length else None


def assess(face_engine, liveness_engine, front, turned, challenge: str, s) -> tuple[str | None, dict]:
    """Judge the two frames. Returns (reason to take them again, or None; the liveness result)."""
    result: dict = {"status": "not_checked", "score": None, "reasons": [], "challenge": challenge}
    if face_engine is None or not s.face_enabled:
        result["reasons"].append("face_unavailable")
        return None, result
    try:
        found, found_turned = face_engine.detect(front), face_engine.detect(turned)
    except Exception as exc:
        log.warning("Face engine failed on a selfie: %s", exc)
        result["reasons"].append("face_unavailable")
        return None, result

    for faces in (found, found_turned):
        if not faces:
            return "face_not_found", result
        if len(faces) > 1 and faces[1].area >= SECOND_FACE_AREA * faces[0].area:
            return "several_faces", result
    face, other = found[0], found_turned[0]
    if face.width < MIN_FACE_PX * 3:
        return "face_too_small", result

    straight, turn = head_turn(face), head_turn(other)
    if straight is None or turn is None:
        result["reasons"].append("challenge_not_checked")
    else:
        result["turn"] = {"front": round(straight, 3), "turned": round(turn, 3)}
        if abs(straight) > FRONT_MAX_TURN:
            return "not_forward", result
        if (turn if challenge == "left" else -turn) < TURNED_MIN_TURN:
            return "not_turned", result

    if similarity(face.embedding, other.embedding) < s.face_different_threshold:
        result["reasons"].append("frames_differ")

    score = None
    if liveness_engine is not None and s.liveness_enabled:
        try:
            score = liveness_engine.score(front, face.bbox)
        except Exception as exc:
            log.warning("Anti-spoofing did not run: %s", exc)
    if score is None:
        result["reasons"].append("spoof_not_checked")
    else:
        result["score"] = round(score, 3)
        if score < s.liveness_threshold:
            result["reasons"].append("spoof_suspected")

    if {"frames_differ", "spoof_suspected"} & set(result["reasons"]):
        result["status"] = "suspect"
    elif not result["reasons"]:
        result["status"] = "live"
    return None, result


def liveness_only():
    """The check ids of selfies taken on their own (not against an ID): reviewed apart from documents."""
    return select(SelfieSession.selfie_check_id).where(SelfieSession.mode == "selfie",
                                                       SelfieSession.selfie_check_id.is_not(None))


def is_liveness_only(db: Session, check_id: str) -> bool:
    return db.scalar(liveness_only().where(SelfieSession.selfie_check_id == check_id).limit(1)) is not None


# ── Inside the check pipeline ───────────────────────────────────────────

def _years_since_issue(check: Check) -> float | None:
    f = (check.docshield or {}).get("fields") or {}
    issued = rules.parse_ad(f.get("issue_date_ad"))
    year = issued.year if issued else rules.approx_ad_year_from_bs(f.get("issue_date_bs"))
    return float(max(0, date.today().year - year)) if year else None


def for_check(db: Session, check: Check, embedding: np.ndarray | None, s) -> dict:
    """The rules.liveness and rules.selfie_match entries of a session's selfie check; {} for other checks."""
    session = db.scalar(select(SelfieSession).where(SelfieSession.selfie_check_id == check.id))
    if session is None or session.liveness is None:
        return {}
    live = session.liveness
    issues = [{"code": r, "severity": "warn", "detail": _DETAIL.get(r, r)} for r in live["reasons"]]
    out = {"liveness": {**live, "issues": issues}}
    if session.mode != "verify":
        return out

    match: dict = {"status": "not_checked", "similarity": None, "percent": None,
                   "id_check_id": session.id_check_id, "issues": []}
    out["selfie_match"] = match
    document = db.get(Check, session.id_check_id) if session.id_check_id else None
    other = from_blob(document.face_embedding) if document else None
    if embedding is None or other is None:
        match["issues"].append({"code": "selfie_not_compared", "severity": "warn",
                                "detail": "The selfie could not be compared with the ID: a face is missing."})
        return out
    # only this session's ID counts here: the customer's other documents are compared separately
    sim = float(np.dot(embedding, other))
    status, _ = rules.judge_face(sim, _years_since_issue(document), False, s)
    match.update(status=status, similarity=round(sim, 3), percent=rules.match_percent(sim))
    if status != "match":
        match["issues"].append({"code": "selfie_id_mismatch", "severity": "warn",
                                "detail": f"The selfie does not clearly match the photo on the ID "
                                          f"({match['percent']}% match)."})
    return out


# ── Reading a session ───────────────────────────────────────────────────

def status_of(db: Session, session: SelfieSession) -> tuple[str, Check | None, Check | None]:
    """(pending | processing | done | expired | failed, selfie check, ID check)"""
    selfie = db.get(Check, session.selfie_check_id) if session.selfie_check_id else None
    document = db.get(Check, session.id_check_id) if session.id_check_id else None
    if session.status == "failed":
        return "failed", selfie, document
    if session.status != "submitted":
        return ("expired" if session.expires_at < utcnow() else "pending"), selfie, document
    if selfie is None or (session.mode == "verify" and document is None):
        return "failed", selfie, document  # deleted since
    running = any(c is not None and c.status == "processing" for c in (selfie, document))
    return ("processing" if running else "done"), selfie, document


def serialize(db: Session, session: SelfieSession) -> dict:
    status, selfie, document = status_of(db, session)
    live = session.liveness
    match = (selfie.rules or {}).get("selfie_match") if selfie else None
    outcome = None
    if status == "done":
        passed = ((live or {}).get("status") == "live"
                  and (session.mode == "selfie" or (match or {}).get("status") == "match")
                  and not any(c.flagged for c in (selfie, document) if c is not None))
        outcome = "passed" if passed else "review"
    elif status == "failed":
        outcome = "review"
    return {
        "session_id": session.id,
        "mode": session.mode,
        "external_ref": session.external_ref,
        "status": status,
        "outcome": outcome,
        "liveness": {k: live[k] for k in ("status", "score", "reasons")} if live else None,
        "match": {k: match[k] for k in ("status", "similarity", "percent")} if match else None,
        "selfie_check_id": session.selfie_check_id,
        "id_check_id": session.id_check_id,
        "expires_at": session.expires_at.isoformat() + "Z",
        "callback": {"url": session.callback_url, "status": session.callback_status} if session.callback_url else None,
    }
