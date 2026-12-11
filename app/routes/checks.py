import ipaddress
import socket
from urllib.parse import urlsplit
import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import storage
from app.auth import Principal, admin_only, can_see, need_role, require_key, staff_only, visible_profiles
from app.config import get_settings
from app.db import get_db
from app.models import Check, Profile, TrainingSample, User
from app.services import checks as svc
from app.services import profiles as profiles_svc
from app.services import selfie as selfie_svc
from app.services import faces as faces_svc
from app.services import audit, purge, signup
from app.services import usage, worker

router = APIRouter(prefix="/v1/checks", tags=["checks"])


def read_upload(upload: UploadFile) -> bytes:
    limit = get_settings().max_upload_mb * 1024 * 1024
    content = upload.file.read(limit + 1)
    if len(content) > limit:
        raise HTTPException(413, f"The file is larger than {get_settings().max_upload_mb} MB.")
    return content


def _get(db: Session, check_id: str, principal: Principal) -> Check:
    check = db.get(Check, check_id)
    if not check or not can_see(db, principal, check.profile_id):
        raise HTTPException(404, "Check not found")
    return check


def _source(principal: Principal) -> str:
    return "key" if principal.profile is not None else "ui"


def _accepts(db: Session, profile: Profile, doc_types: list[str | None]) -> None:
    allowed = profiles_svc.effective(db, profile).doc_types
    if allowed:
        for t in doc_types:
            if svc.normalize_doc_type(t) not in allowed:
                raise HTTPException(422, f"Profile '{profile.slug}' accepts only: {', '.join(allowed)}. Send doc_type.")


def _profile_for(db: Session, principal: Principal, slug: str | None):
    """The profile a new check is made under: the key's own, else the one named, else the default (for a
    user, their only one)."""
    if principal.profile is not None:
        profile = principal.profile
    elif slug:
        profile = profiles_svc.by_slug(db, slug.strip().lower())
        if profile is None or not can_see(db, principal, profile.id):
            raise HTTPException(422, f"No profile '{slug}'.")
    elif principal.is_admin:
        profile = profiles_svc.default_profile(db)
    else:
        mine = visible_profiles(db, principal)
        if not mine:
            raise HTTPException(422, "No project assigned: ask the administrator to give you access to a project first.")
        if len(mine) > 1:
            raise HTTPException(422, "You have several projects: say which one with the profile field.")
        profile = db.get(Profile, mine[0])
    return profile


def _sample_id(db: Session, check_id: str) -> str | None:
    return db.scalar(select(TrainingSample.id).where(TrainingSample.check_id == check_id))


def _public_url(url: str) -> bool:
    """Every address the name stands for is a public one."""
    try:
        host = urlsplit(url).hostname
        found = socket.getaddrinfo(host, None) if host else []
        return bool(found) and all(ipaddress.ip_address(a[4][0].split("%")[0]).is_global for a in found)
    except (OSError, ValueError):
        return False


def _stranger(db: Session, principal: Principal, prof: Profile) -> bool:
    """The caller, or the owner of the key/project, signed up on their own."""
    uid = principal.key_user_id or prof.owner_id
    owner = db.get(User, uid) if uid else None
    return signup.is_signed_up(principal.user) or signup.is_signed_up(owner)


@router.post("", status_code=201)
def create_check(
    image: UploadFile = File(...),
    doc_type: Optional[str] = Form(None, description="citizenship, national_id, passport, drivers_license, id_card, other"),
    external_ref: Optional[str] = Form(None, description="Your own reference, e.g. a KYC submission id"),
    source: Literal["api", "ui"] = Form("api"),
    mode: Literal["sync", "async"] = Form("sync", description="async: answer 202 at once and check in the background"),
    callback_url: Optional[str] = Form(None, description="POST the finished result here (https recommended)"),
    profile: Optional[str] = Form(None, description="Profile (use case) slug. A profile's own key decides it itself."),
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_key),
):
    prof = _profile_for(db, principal, profile)
    need_role(db, principal, prof.id, "reviewer")
    with usage.metered(db, prof, _source(principal), 1, status=202 if mode == "async" else 201,
                       actor=principal.user, key_user_id=principal.key_user_id):
        _accepts(db, prof, [doc_type])
        content = read_upload(image)
        callback_url = (callback_url or "").strip() or None
        if callback_url and not callback_url.lower().startswith(("http://", "https://")):
            raise HTTPException(422, "callback_url must be an http(s) URL")
        # strangers can sign up, so their callbacks must not reach into this network
        if callback_url and not principal.is_admin and _stranger(db, principal, prof) and not _public_url(callback_url):
            raise HTTPException(422, "callback_url must be an address on the public internet")
        try:
            check = svc.create_check(db, content=content, doc_type=doc_type, external_ref=external_ref,
                                     source=source, callback_url=callback_url, profile=prof)
        except storage.InvalidImage as exc:
            raise HTTPException(422, str(exc))
    if mode == "async":
        worker.submit(check.id)
        return JSONResponse(svc.serialize(check), status_code=202)
    worker.process_now(db, check)
    if check.callback_url:
        worker.submit_callback(check.id)
    return svc.serialize(check)


@router.post("/batch", status_code=202)
def create_batch(
    images: list[UploadFile] = File(..., description="Several images of one person, e.g. a citizenship and a selfie"),
    doc_types: list[str] = Form(default=[], description="One per image, in the same order (empty = detect)"),
    external_ref: Optional[str] = Form(None, description="Same person = same ref. Made up when left empty."),
    source: Literal["api", "ui"] = Form("api"),
    profile: Optional[str] = Form(None, description="Profile (use case) slug. A profile's own key decides it itself."),
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_key),
):
    """Send several images of one person at once. They are checked one after another under one ref
    (documents first, plain photos last, so each photo is compared with the documents), and
    GET /v1/customers/{ref} then gives the face match between every pair."""
    if not 1 <= len(images) <= 10:
        raise HTTPException(422, "Send between 1 and 10 images.")
    types = list(doc_types) + [""] * (len(images) - len(doc_types))
    prof = _profile_for(db, principal, profile)
    need_role(db, principal, prof.id, "reviewer")
    ref = (external_ref or "").strip()[:191] or f"person-{uuid.uuid4().hex[:8]}"
    created = []
    with usage.metered(db, prof, _source(principal), len(images), status=202,
                       actor=principal.user, key_user_id=principal.key_user_id):
        _accepts(db, prof, types)
        items = [(read_upload(img), t) for img, t in zip(images, types)]
        items.sort(key=lambda it: it[1] in faces_svc.PHOTO_ONLY_TYPES)  # stable: photos last
        try:
            for content, t in items:
                created.append(svc.create_check(db, content=content, doc_type=t, external_ref=ref, source=source, profile=prof))
        except storage.InvalidImage as exc:
            for c in created:  # nothing half-sent
                db.delete(c)
            db.commit()
            raise HTTPException(422, str(exc))
    worker.submit_many([c.id for c in created])
    return {"external_ref": ref, "checks": [svc.serialize(c) for c in created]}


@router.get("")
def list_checks(
    flagged: Optional[bool] = None,
    review_status: Optional[Literal["pending", "reviewed"]] = None,
    status: Optional[Literal["processing", "done", "error"]] = None,
    doc_type: Optional[str] = None,
    external_ref: Optional[str] = None,
    kind: Optional[Literal["document", "selfie"]] = Query(None, description="selfie: liveness-only selfie checks; document: the rest"),
    profile: Optional[str] = Query(None, description="Only this profile (keys and users only ever see their own)"),
    training_status: Optional[Literal["pending", "approved", "rejected"]] = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_key),
):
    q = select(Check)
    mine = visible_profiles(db, principal)
    if mine is not None:
        q = q.where(Check.profile_id.in_(mine))
    if profile and principal.profile is None:
        q = q.where(Check.profile_slug == profile)
    if training_status:
        q = q.where(Check.training_status == training_status)
    if flagged is not None:
        q = q.where(Check.flagged.is_(flagged))
    if review_status:
        q = q.where(Check.review_status == review_status)
    if status:
        q = q.where(Check.status == status)
    if doc_type:
        q = q.where(Check.doc_type_hint == svc.normalize_doc_type(doc_type))
    if external_ref:
        q = q.where(Check.external_ref == external_ref)
    if kind == "selfie" and not selfie_svc.allowed(db, principal):
        raise HTTPException(403, "You do not have access to selfie checks. Ask the superadmin.")
    if kind or not selfie_svc.allowed(db, principal):  # selfies on their own are for the module only
        ids = selfie_svc.liveness_only()
        q = q.where(Check.id.in_(ids) if kind == "selfie" else Check.id.not_in(ids))
    total = db.scalar(select(func.count()).select_from(q.subquery()))
    rows = db.scalars(
        q.order_by(Check.review_status.asc(), Check.flagged.desc(), Check.created_at.desc())
        .limit(limit).offset(offset)
    ).all()
    samples = dict(db.execute(
        select(TrainingSample.check_id, TrainingSample.id).where(TrainingSample.check_id.in_([c.id for c in rows]))
    ).all()) if rows else {}
    return {"total": total, "items": [svc.serialize(c, samples.get(c.id)) for c in rows]}


@router.get("/{check_id}")
def get_check(check_id: str, db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    check = _get(db, check_id, principal)
    if selfie_svc.is_liveness_only(db, check.id) and not selfie_svc.allowed(db, principal):
        raise HTTPException(403, "You do not have access to selfie checks. Ask the superadmin.")
    return svc.serialize(check, _sample_id(db, check_id))


@router.get("/{check_id}/image")
def get_check_image(check_id: str, db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    check = _get(db, check_id, principal)
    path = storage.absolute(check.image_path)
    if not path.exists():
        raise HTTPException(404, "Image file is missing")
    return FileResponse(path, media_type=check.image_mime)


@router.get("/{check_id}/face")
def get_check_face(check_id: str, db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    """The photo cropped from the document (stage 3)."""
    check = _get(db, check_id, principal)
    if not check.face_crop_path:
        raise HTTPException(404, "No face was found on this document")
    path = storage.absolute(check.face_crop_path)
    if not path.exists():
        raise HTTPException(404, "Face crop file is missing")
    return FileResponse(path, media_type="image/jpeg")


@router.delete("/{check_id}")
def delete_check(check_id: str, db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    check = _get(db, check_id, principal)
    need_role(db, principal, check.profile_id, "owner")
    ref, slug = check.external_ref, check.profile_slug
    purge.delete_checks(db, [check])
    audit.record(db, principal, "check deleted", check_id, {"project": slug, "reference": ref})
    return {"deleted": True}


class RerunIn(BaseModel):
    doc_type: Optional[str] = Field(None, max_length=64, description="Judge it as this type (empty = detect again)")


@router.post("/{check_id}/rerun", status_code=202)
def rerun_check(check_id: str, body: RerunIn, db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    """Run the engines and rules again on the stored image, in the background. The staff review is kept;
    a callback_url is told the new result."""
    check = _get(db, check_id, principal)
    need_role(db, principal, check.profile_id, "reviewer")
    if check.status == "processing":
        raise HTTPException(409, "This check is still running.")
    allowed = profiles_svc.effective(db, db.get(Profile, check.profile_id) if check.profile_id else None).doc_types
    if allowed and svc.normalize_doc_type(body.doc_type) not in allowed:
        raise HTTPException(422, f"Profile '{check.profile_slug}' accepts only: {', '.join(allowed)}. Choose one.")
    api = (db.get(Profile, check.profile_id) if check.profile_id else None) or profiles_svc.default_profile(db)
    with usage.metered(db, api, _source(principal), 1, status=202,
                       actor=principal.user, key_user_id=principal.key_user_id):  # it runs the engines again
        check.doc_type_hint = svc.normalize_doc_type(body.doc_type)
        check.status, check.verdict, check.flagged = "processing", "processing", False
        check.flag_reasons, check.notes = [], []
        db.commit()
    worker.submit(check.id)
    return svc.serialize(check, _sample_id(db, check.id))


class ReviewIn(BaseModel):
    label: Literal["real", "fake"]
    doc_type: str = Field(min_length=1, max_length=64)
    fraud_type: Optional[str] = Field(None, max_length=64)
    note: Optional[str] = Field(None, max_length=2000)
    reviewer: Optional[str] = Field(None, max_length=191, description="Name of the staff member")


@router.post("/{check_id}/review")
def review_check(check_id: str, body: ReviewIn, db: Session = Depends(get_db), principal: Principal = Depends(staff_only)):
    check = _get(db, check_id, principal)
    need_role(db, principal, check.profile_id, "reviewer")
    if selfie_svc.is_liveness_only(db, check.id) and not selfie_svc.allowed(db, principal):
        raise HTTPException(403, "You do not have access to selfie checks. Ask the superadmin.")
    name = (principal.user.full_name or principal.user.username) if principal.user else body.reviewer
    try:
        sample = svc.review(db, check, label=body.label, doc_type=body.doc_type, fraud_type=body.fraud_type,
                            note=body.note, by=(name or "admin").strip() or "admin", train=principal.is_admin)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    audit.record(db, principal, "check reviewed", check_id, {"project": check.profile_slug, "decision": body.label})
    return svc.serialize(check, sample.id if sample else None)


@router.post("/{check_id}/training/reject")
def reject_for_training(check_id: str, db: Session = Depends(get_db), principal: Principal = Depends(admin_only)):
    """Keep the user's decision on the check, but do not learn from it. (To approve it, send the review.)"""
    check = _get(db, check_id, principal)
    if check.training_status != "pending":
        raise HTTPException(409, "This check is not waiting for approval.")
    check.training_status = "rejected"
    db.commit()
    return svc.serialize(check)
