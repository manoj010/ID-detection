"""Profiles ("APIs" in the UI): use cases (kyc, insurance...) with their own keys and settings.

A user sees and changes only their own; the super admin sees all of them."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import Principal, can_see, staff_only, visible_profiles
from app.db import get_db
from app.models import Check, Profile, ProfileKey, Template, User
from app.services import profiles as svc
from app.services.checks import iso

router = APIRouter(prefix="/v1/profiles", tags=["profiles"])


class ProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=191)
    slug: Optional[str] = Field(None, description="Short id, e.g. kyc. Made from the name when empty. Cannot change later.")
    preset: Optional[str] = Field(None, description="Template to start from, e.g. kyc (see /v1/profiles/presets)")
    overrides: Optional[dict] = None


class ProfilePatch(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=191)
    overrides: Optional[dict] = Field(None, description="Replaces the profile's overrides ({} = follow the defaults)")


class KeyIn(BaseModel):
    label: Optional[str] = Field(None, max_length=191)


def _get(db: Session, slug: str, principal: Principal) -> Profile:
    profile = svc.by_slug(db, slug)
    if profile is None or not can_see(db, principal, profile.id):
        raise HTTPException(404, "Profile not found")
    return profile


@router.get("")
def list_profiles(db: Session = Depends(get_db), principal: Principal = Depends(staff_only)):
    keys = dict(db.execute(select(ProfileKey.profile_id, func.count()).group_by(ProfileKey.profile_id)).all())
    checks = dict(db.execute(select(Check.profile_id, func.count()).group_by(Check.profile_id)).all())
    q = select(Profile).order_by(Profile.is_default.desc(), Profile.name)
    mine = visible_profiles(db, principal)
    if mine is not None:
        q = q.where(Profile.id.in_(mine))
    rows = db.scalars(q).all()
    owners = dict(db.execute(select(User.id, User.username)).all()) if principal.is_admin else {}
    return {"items": [{"slug": p.slug, "name": p.name, "is_default": p.is_default, "keys": keys.get(p.id, 0),
                       "owner": owners.get(p.owner_id),
                       "checks": checks.get(p.id, 0), "changed": sorted(p.overrides or {})} for p in rows]}


@router.get("/presets")
def presets(db: Session = Depends(get_db)):
    """The templates a new API can start from."""
    rows = db.scalars(select(Template).order_by(Template.name)).all()
    return {t.slug: {"name": t.name, "overrides": t.overrides} for t in rows}


@router.post("", status_code=201)
def create_profile(body: ProfileIn, db: Session = Depends(get_db), principal: Principal = Depends(staff_only)):
    try:
        slug = svc.clean_slug(body.slug or body.name)
        owner = None if principal.is_admin else principal.user
        if owner and owner.max_apis is not None:
            have = db.scalar(select(func.count()).select_from(Profile).where(Profile.owner_id == owner.id)) or 0
            if have >= owner.max_apis:
                raise HTTPException(403, f"Your plan allows {owner.max_apis} API(s). Delete one or ask for a bigger plan.")
        if owner:
            slug = svc.free_slug(db, slug, owner.username)  # never says what other users have
        elif svc.by_slug(db, slug):
            raise ValueError(f"A profile '{slug}' already exists.")
        overrides = body.overrides
        if body.preset:
            template = svc.template_by_slug(db, body.preset)
            if template is None:
                raise ValueError(f"No template '{body.preset}'.")
            overrides = {**svc.copy_of(db, template), **(overrides or {})}
        profile = Profile(slug=slug, name=body.name.strip(), is_default=False, overrides=svc.validate(db, overrides),
                          owner_id=owner.id if owner else None)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    db.add(profile)
    db.commit()
    return svc.describe(db, profile)


@router.get("/{slug}")
def get_profile(slug: str, db: Session = Depends(get_db), principal: Principal = Depends(staff_only)):
    return svc.describe(db, _get(db, slug, principal))


@router.put("/{slug}")
def update_profile(slug: str, body: ProfilePatch, db: Session = Depends(get_db),
                   principal: Principal = Depends(staff_only)):
    profile = _get(db, slug, principal)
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
def delete_profile(slug: str, db: Session = Depends(get_db), principal: Principal = Depends(staff_only)):
    profile = _get(db, slug, principal)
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
def list_keys(slug: str, db: Session = Depends(get_db), principal: Principal = Depends(staff_only)):
    profile = _get(db, slug, principal)
    rows = db.scalars(select(ProfileKey).where(ProfileKey.profile_id == profile.id).order_by(ProfileKey.created_at)).all()
    return {"items": [{"id": k.id, "prefix": k.prefix, "label": k.label, "created_at": iso(k.created_at),
                       "last_used_at": iso(k.last_used_at)} for k in rows]}


@router.post("/{slug}/keys", status_code=201)
def create_key(slug: str, body: KeyIn, db: Session = Depends(get_db), principal: Principal = Depends(staff_only)):
    """The key is in this answer only: it cannot be shown again."""
    row, plain = svc.create_key(db, _get(db, slug, principal), body.label)
    return {"id": row.id, "key": plain, "prefix": row.prefix, "label": row.label,
            "note": "Copy it now. Only its hash is stored."}


@router.delete("/{slug}/keys/{key_id}")
def delete_key(slug: str, key_id: str, db: Session = Depends(get_db), principal: Principal = Depends(staff_only)):
    profile = _get(db, slug, principal)
    row = db.get(ProfileKey, key_id)
    if row is None or row.profile_id != profile.id:
        raise HTTPException(404, "Key not found")
    db.delete(row)
    db.commit()
    return {"deleted": True}
