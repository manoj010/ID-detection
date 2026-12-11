"""Selfie sessions (for the calling system) and the capture page's calls (for the person)."""

from __future__ import annotations

import secrets
import uuid
from datetime import timedelta
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app import storage
from app.auth import Principal, can_see, need_role, require_key
from app.config import get_settings
from app.db import get_db
from app.engines import get_engines
from app.models import Profile, ProfileAccess, SelfieSession, User, utcnow
from app.routes.checks import _accepts, _get, _profile_for, _public_url, _source, _stranger, read_upload
from app.services import audit, usage, worker
from app.services import checks as checks_svc
from app.services import profiles as profiles_svc
from app.services import selfie as svc

router = APIRouter(prefix="/v1/selfie", tags=["selfie"])
capture = APIRouter(prefix="/v1/capture", tags=["selfie capture"])  # the link's token is the credential

GONE = "This link does not work any more. Ask for a new one."
UNAVAILABLE = "This link cannot be used right now. Contact whoever sent it."
NO_ACCESS = "You do not have access to selfie checks. Ask the superadmin."


def _need_module(db: Session, principal: Principal, profile: Profile | None = None) -> None:
    if not svc.allowed(db, principal, profile):
        raise HTTPException(403, NO_ACCESS)


class SessionIn(BaseModel):
    mode: Literal["selfie", "verify"]
    external_ref: Optional[str] = None
    id_check_id: Optional[str] = None
    id_doc_type: Optional[str] = None
    callback_url: Optional[str] = None
    return_url: Optional[str] = None
    profile: Optional[str] = None


def _url(db: Session, principal: Principal, prof: Profile, value: str | None, name: str) -> str | None:
    value = (value or "").strip() or None
    if value and not value.lower().startswith(("http://", "https://")):
        raise HTTPException(422, f"{name} must be an http(s) URL")
    if value and not principal.is_admin and _stranger(db, principal, prof) and not _public_url(value):
        raise HTTPException(422, f"{name} must be an address on the public internet")
    return value


@router.post("/sessions", status_code=201)
def create_session(body: SessionIn, request: Request, db: Session = Depends(get_db),
                   principal: Principal = Depends(require_key)):
    """Make a one-time link on which a person takes a live selfie (mode verify: also against their ID)."""
    prof = _profile_for(db, principal, body.profile)
    need_role(db, principal, prof.id, "reviewer")
    if body.mode == "selfie" and (body.callback_url or body.return_url):
        _need_module(db, principal, prof)
    ref = (body.external_ref or "").strip()[:191]
    doc_type = checks_svc.normalize_doc_type(body.id_doc_type)
    document = None
    if body.id_check_id:
        if body.mode != "verify":
            raise HTTPException(422, "id_check_id is only used with mode verify.")
        document = _get(db, body.id_check_id, principal)
        if document.profile_id != prof.id:
            raise HTTPException(422, "That check belongs to another project.")
        if ref and document.external_ref and ref != document.external_ref:
            raise HTTPException(422, "external_ref differs from the ID check's.")
        ref = ref or document.external_ref or ""
    elif body.mode == "verify":
        _accepts(db, prof, [doc_type])
    callback_url = _url(db, principal, prof, body.callback_url, "callback_url")
    return_url = _url(db, principal, prof, body.return_url, "return_url")
    ref = ref or f"person-{uuid.uuid4().hex[:8]}"
    if document is not None and not document.external_ref:
        document.external_ref = ref  # or the selfie would find the same face "under another customer"

    token = secrets.token_urlsafe(32)
    session = SelfieSession(
        token_hash=svc.hash_token(token), profile_id=prof.id,
        user_id=principal.user.id if principal.user else principal.key_user_id,
        source=_source(principal), mode=body.mode, external_ref=ref, id_doc_type=doc_type,
        challenge=secrets.choice(("left", "right")), id_check_id=document.id if document else None,
        expires_at=utcnow() + timedelta(minutes=svc.MINUTES),
        callback_url=callback_url, return_url=return_url,
    )
    db.add(session)
    db.commit()
    audit.record(db, principal, "selfie link created", prof.slug, {"mode": body.mode, "session": session.id})
    base = (get_settings().public_url or str(request.base_url)).rstrip("/")
    return {"session_id": session.id, "capture_url": f"{base}/capture/{token}",
            "expires_at": session.expires_at.isoformat() + "Z", "external_ref": ref}


@router.get("/sessions")
def list_sessions(id_check_id: str, db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    """The selfies taken to be compared with one checked document, newest first."""
    _get(db, id_check_id, principal)
    rows = db.scalars(select(SelfieSession).where(SelfieSession.id_check_id == id_check_id,
                                                  SelfieSession.selfie_check_id.is_not(None))
                      .order_by(SelfieSession.created_at.desc()).limit(5)).all()
    return {"items": [svc.serialize(db, s) for s in rows]}


@router.get("/sessions/{session_id}")
def get_session(session_id: str, db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    session = db.get(SelfieSession, session_id)
    if session is None or not can_see(db, principal, session.profile_id):
        raise HTTPException(404, "Session not found")
    out = svc.serialize(db, session)
    if session.mode == "selfie" and not svc.allowed(db, principal):
        # without the module a selfie on its own only says that it was taken, so that ID check can match it
        return {k: out[k] for k in ("session_id", "mode", "status", "external_ref", "selfie_check_id")}
    return out


class CompareIn(BaseModel):
    id_check_id: str


@router.post("/sessions/{session_id}/compare")
def compare(session_id: str, body: CompareIn, db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    """Match a selfie that was already taken (mode selfie) against a checked document."""
    session = db.get(SelfieSession, session_id)
    if session is None or not can_see(db, principal, session.profile_id):
        raise HTTPException(404, "Session not found")
    need_role(db, principal, session.profile_id, "reviewer")
    document = _get(db, body.id_check_id, principal)
    if document.profile_id != session.profile_id:
        raise HTTPException(422, "That check belongs to another project.")
    status, selfie, _ = svc.status_of(db, session)
    if status != "done" or session.mode != "selfie" or document.status != "done" or document.id == selfie.id:
        raise HTTPException(409, "Only a finished selfie, not yet matched, can be compared with a finished check.")
    ref = document.external_ref or session.external_ref
    document.external_ref = selfie.external_ref = session.external_ref = ref  # one person
    session.mode, session.id_check_id = "verify", document.id
    selfie.status, selfie.verdict, selfie.flagged = "processing", "processing", False
    selfie.flag_reasons, selfie.notes = [], []
    db.commit()
    worker.submit(selfie.id)
    return svc.serialize(db, session)


def _by_token(db: Session, token: str) -> SelfieSession:
    session = db.scalar(select(SelfieSession).where(SelfieSession.token_hash == svc.hash_token(token)))
    if session is None:
        raise HTTPException(404, GONE)
    return session


def _state(db: Session, session: SelfieSession) -> dict:
    status = svc.status_of(db, session)[0]
    out = {"status": status}
    if status in ("processing", "done") and session.return_url:
        sep = "&" if "?" in session.return_url else "?"
        out["return_url"] = f"{session.return_url}{sep}session_id={session.id}"
    return out


@capture.get("/{token}")
def capture_info(token: str, db: Session = Depends(get_db)):
    """What the page needs to know. Never scores or reasons: they would help tune an attack."""
    session = _by_token(db, token)
    return {**_state(db, session), "mode": session.mode, "challenge": session.challenge,
            "needs_id": session.mode == "verify" and not session.id_check_id,
            "attempts_left": svc.MAX_ATTEMPTS - session.attempts}


@capture.get("/{token}/status")
def capture_status(token: str, db: Session = Depends(get_db)):
    return _state(db, _by_token(db, token))


def _may_still_use(db: Session, session: SelfieSession, profile: Profile) -> bool:
    """The person who made the link must still have the project (and the module, if the result goes elsewhere)."""
    if not session.user_id:
        return True
    user = db.get(User, session.user_id)
    if user is None or (session.mode == "selfie" and (session.callback_url or session.return_url)
                        and not svc.user_has(user)):
        return False
    return (user.role == "superadmin" or profile.owner_id == user.id
            or db.get(ProfileAccess, (profile.id, user.id)) is not None)


@capture.post("/{token}", status_code=202)
def submit(token: str, front: UploadFile = File(...), turned: UploadFile = File(...),
           id_image: Optional[UploadFile] = File(None), db: Session = Depends(get_db)):
    session = _by_token(db, token)
    needs_id = session.mode == "verify" and not session.id_check_id
    if needs_id and id_image is None:
        raise HTTPException(422, "Add a photo of your ID.")
    # claim the session, so that one link gives one result however often it is posted
    claimed = db.execute(update(SelfieSession).where(
        SelfieSession.id == session.id, SelfieSession.status == "pending", SelfieSession.expires_at >= utcnow(),
    ).values(status="submitting")).rowcount
    db.commit()
    if not claimed:
        raise HTTPException(410, GONE)
    try:
        return _submit(db, session, front, turned, id_image if needs_id else None)
    except BaseException:
        db.rollback()
        if session.status == "submitting":  # nothing was settled: the person may try again
            session.status = "pending"
            db.commit()
        raise


def _submit(db: Session, session: SelfieSession, front: UploadFile, turned: UploadFile,
            id_image: UploadFile | None) -> dict:
    profile = db.get(Profile, session.profile_id)
    if profile is None or not _may_still_use(db, session, profile):
        raise HTTPException(403, UNAVAILABLE)
    front_bytes, turned_bytes = read_upload(front), read_upload(turned)
    id_bytes = read_upload(id_image) if id_image is not None else None
    try:
        front_img = storage.read_image(front_bytes)[0]
        turned_img = storage.read_image(turned_bytes)[0]
        if id_bytes is not None:
            storage.read_image(id_bytes)
    except storage.InvalidImage as exc:
        raise HTTPException(422, str(exc))

    engines = get_engines()
    settings = profiles_svc.effective(db, profile).settings
    retry, live = svc.assess(engines.face, engines.liveness, front_img, turned_img, session.challenge, settings)
    if retry:
        session.attempts += 1
        left = max(0, svc.MAX_ATTEMPTS - session.attempts)
        session.status = "pending" if left else "failed"
        if not left:
            session.liveness = {**live, "reasons": [retry]}
        db.commit()
        if not left:
            worker.submit_session_callback(session.id)
        raise HTTPException(422, {"code": retry, "message": svc.RETRY[retry], "attempts_left": left})

    ids: list[str] = []
    try:
        with usage.metered(db, profile, session.source, 2 if id_bytes else 1, status=202,
                           key_user_id=session.user_id):
            if id_bytes is not None:  # the ID first, so the selfie can be compared with it
                document = checks_svc.create_check(db, content=id_bytes, doc_type=session.id_doc_type,
                                                   external_ref=session.external_ref, source=session.source,
                                                   profile=profile)
                session.id_check_id = document.id
                ids.append(document.id)
            selfie = checks_svc.create_check(db, content=front_bytes, doc_type="selfie",
                                             external_ref=session.external_ref, source=session.source,
                                             profile=profile)
    except HTTPException:  # a limit of the account: not the person's business
        raise HTTPException(403, UNAVAILABLE)
    session.selfie_check_id = selfie.id
    session.liveness = live
    session.status = "submitted"
    db.commit()
    worker.submit_many(ids + [selfie.id])
    return _state(db, session)
