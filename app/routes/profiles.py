"""Profiles: use cases (kyc, insurance...) with their own API keys and settings (admin only)."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Check, Profile, ProfileKey
from app.services import profiles as svc
from app.services.checks import iso

router = APIRouter(prefix="/v1/profiles", tags=["profiles"])


class ProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=191)
    slug: Optional[str] = Field(None, description="Short id, e.g. kyc. Made from the name when empty. Cannot change later.")
    preset: Optional[str] = Field(None, description="Start from kyc, insurance or relaxed")
    overrides: Optional[dict] = None


class ProfilePatch(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=191)
    overrides: Optional[dict] = Field(None, description="Replaces the profile's overrides ({} = follow the defaults)")


class KeyIn(BaseModel):
    label: Optional[str] = Field(None, max_length=191)


def _get(db: Session, slug: str) -> Profile:
    profile = svc.by_slug(db, slug)
    if profile is None:
        raise HTTPException(404, "Profile not found")
    return profile


@router.get("")
def list_profiles(db: Session = Depends(get_db)):
    keys = dict(db.execute(select(ProfileKey.profile_id, func.count()).group_by(ProfileKey.profile_id)).all())
    checks = dict(db.execute(select(Check.profile_id, func.count()).group_by(Check.profile_id)).all())
    rows = db.scalars(select(Profile).order_by(Profile.is_default.desc(), Profile.name)).all()
    return {"items": [{"slug": p.slug, "name": p.name, "is_default": p.is_default, "keys": keys.get(p.id, 0),
                       "checks": checks.get(p.id, 0), "changed": sorted(p.overrides or {})} for p in rows]}


@router.get("/presets")
def presets():
    return PRESETS_VIEW


PRESETS_VIEW = {k: {"name": v["name"], "overrides": v["overrides"]} for k, v in svc.PRESETS.items()}


@router.post("", status_code=201)
def create_profile(body: ProfileIn, db: Session = Depends(get_db)):
    try:
        slug = svc.clean_slug(body.slug or body.name)
        if svc.by_slug(db, slug):
            raise ValueError(f"A profile '{slug}' already exists.")
        overrides = body.overrides
        if body.preset:
            if body.preset not in svc.PRESETS:
                raise ValueError("Unknown preset (use " + ", ".join(svc.PRESETS) + ").")
            overrides = {**svc.PRESETS[body.preset]["overrides"], **(overrides or {})}
        profile = Profile(slug=slug, name=body.name.strip(), is_default=False, overrides=svc.validate(db, overrides))
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    db.add(profile)
    db.commit()
    return svc.describe(db, profile)


@router.get("/{slug}")
def get_profile(slug: str, db: Session = Depends(get_db)):
    return svc.describe(db, _get(db, slug))


@router.put("/{slug}")
def update_profile(slug: str, body: ProfilePatch, db: Session = Depends(get_db)):
    profile = _get(db, slug)
    if profile.is_default:
        raise HTTPException(422, "The default profile is the defaults themselves: change them in the Rules and Settings tabs.")
    try:
        if body.overrides is not None:
            fresh = svc.validate(db, body.overrides)
            # the secret is never sent to the browser, so leaving it out of a save keeps it ("" removes it)
            kept = (profile.overrides or {}).get("callback_secret")
            if kept and "callback_secret" not in body.overrides:
                fresh["callback_secret"] = kept
            profile.overrides = fresh
        if body.name is not None:
            profile.name = body.name.strip()
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    db.commit()
    return svc.describe(db, profile)


@router.delete("/{slug}")
def delete_profile(slug: str, db: Session = Depends(get_db)):
    profile = _get(db, slug)
    if profile.is_default:
        raise HTTPException(409, "The default profile cannot be deleted.")
    n = db.scalar(select(func.count()).select_from(Check).where(Check.profile_id == profile.id)) or 0
    if n:
        raise HTTPException(409, f"This profile has {n} check(s). Delete them first (the data is kept apart per profile).")
    for key in db.scalars(select(ProfileKey).where(ProfileKey.profile_id == profile.id)).all():
        db.delete(key)
    db.delete(profile)
    db.commit()
    return {"deleted": True}


@router.get("/{slug}/keys")
def list_keys(slug: str, db: Session = Depends(get_db)):
    profile = _get(db, slug)
    rows = db.scalars(select(ProfileKey).where(ProfileKey.profile_id == profile.id).order_by(ProfileKey.created_at)).all()
    return {"items": [{"id": k.id, "prefix": k.prefix, "label": k.label, "created_at": iso(k.created_at),
                       "last_used_at": iso(k.last_used_at)} for k in rows]}


@router.post("/{slug}/keys", status_code=201)
def create_key(slug: str, body: KeyIn, db: Session = Depends(get_db)):
    """The key is in this answer only: it cannot be shown again."""
    row, plain = svc.create_key(db, _get(db, slug), body.label)
    return {"id": row.id, "key": plain, "prefix": row.prefix, "label": row.label,
            "note": "Copy it now. Only its hash is stored."}


@router.delete("/{slug}/keys/{key_id}")
def delete_key(slug: str, key_id: str, db: Session = Depends(get_db)):
    profile = _get(db, slug)
    row = db.get(ProfileKey, key_id)
    if row is None or row.profile_id != profile.id:
        raise HTTPException(404, "Key not found")
    db.delete(row)
    db.commit()
    return {"deleted": True}
