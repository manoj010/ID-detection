import uuid
from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app import storage
from app.auth import Principal, admin_only, require_key
from app.config import get_settings
from app.db import get_db
from app.models import Check, TrainingSample
from app.services import checks as svc
from app.services import profiles as profiles_svc
from app.services import faces as faces_svc
from app.services import worker

router = APIRouter(prefix="/v1/checks", tags=["checks"])


def read_upload(upload: UploadFile) -> bytes:
    limit = get_settings().max_upload_mb * 1024 * 1024
    content = upload.file.read(limit + 1)
    if len(content) > limit:
        raise HTTPException(413, f"The file is larger than {get_settings().max_upload_mb} MB.")
    return content


def _get(db: Session, check_id: str, principal: Principal) -> Check:
    check = db.get(Check, check_id)
    if not check or (principal.profile is not None and check.profile_id != principal.profile.id):
        raise HTTPException(404, "Check not found")
    return check


def _profile_for(db: Session, principal: Principal, slug: str | None, doc_types: list[str | None]):
    """The profile a new check is made under: the key's own, else the one named, else the default.
    A profile that accepts only some document types refuses the others."""
    if principal.profile is not None:
        profile = principal.profile
    elif slug:
        profile = profiles_svc.by_slug(db, slug.strip().lower())
        if profile is None:
            raise HTTPException(422, f"No profile '{slug}'.")
    else:
        profile = profiles_svc.default_profile(db)
    allowed = profiles_svc.effective(db, profile).doc_types
    if allowed:
        for t in doc_types:
            if svc.normalize_doc_type(t) not in allowed:
                raise HTTPException(422, f"Profile '{profile.slug}' accepts only: {', '.join(allowed)}. Send doc_type.")
    return profile


def _sample_id(db: Session, check_id: str) -> str | None:
    return db.scalar(select(TrainingSample.id).where(TrainingSample.check_id == check_id))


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
    prof = _profile_for(db, principal, profile, [doc_type])
    content = read_upload(image)
    callback_url = (callback_url or "").strip() or None
    if callback_url and not callback_url.lower().startswith(("http://", "https://")):
        raise HTTPException(422, "callback_url must be an http(s) URL")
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
    prof = _profile_for(db, principal, profile, types)
    ref = (external_ref or "").strip()[:191] or f"person-{uuid.uuid4().hex[:8]}"
    items = [(read_upload(img), t) for img, t in zip(images, types)]
    items.sort(key=lambda it: it[1] in faces_svc.PHOTO_ONLY_TYPES)  # stable: photos last
    created = []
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
    profile: Optional[str] = Query(None, description="Only this profile (a profile's own key is always limited to its own)"),
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
    principal: Principal = Depends(require_key),
):
    q = select(Check)
    if principal.profile is not None:
        q = q.where(Check.profile_id == principal.profile.id)
    elif profile:
        q = q.where(Check.profile_slug == profile)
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
    return svc.serialize(_get(db, check_id, principal), _sample_id(db, check_id))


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
    path, crop = check.image_path, check.face_crop_path
    db.execute(update(TrainingSample).where(TrainingSample.check_id == check_id).values(check_id=None))
    db.delete(check)
    db.commit()
    # the file may be shared by another check with the same content
    if not db.scalar(select(Check.id).where(Check.image_path == path)):
        storage.absolute(path).unlink(missing_ok=True)
    if crop and not db.scalar(select(Check.id).where(Check.face_crop_path == crop)):
        storage.absolute(crop).unlink(missing_ok=True)
    return {"deleted": True}


class ReviewIn(BaseModel):
    label: Literal["real", "fake"]
    doc_type: str = Field(min_length=1, max_length=64)
    fraud_type: Optional[str] = Field(None, max_length=64)
    note: Optional[str] = Field(None, max_length=2000)
    reviewer: Optional[str] = Field(None, max_length=191, description="Name of the staff member")


@router.post("/{check_id}/review")
def review_check(check_id: str, body: ReviewIn, db: Session = Depends(get_db), principal: Principal = Depends(admin_only)):
    check = _get(db, check_id, principal)
    try:
        sample = svc.review(db, check, label=body.label, doc_type=body.doc_type, fraud_type=body.fraud_type,
                            note=body.note, by=(body.reviewer or "admin").strip() or "admin")
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return svc.serialize(check, sample.id)
