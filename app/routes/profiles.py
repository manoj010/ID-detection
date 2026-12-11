"""Profiles ("APIs" in the UI): use cases (kyc, insurance...) with their own keys and settings.

A user sees and changes only their own; the super admin sees all of them."""

from typing import Literal, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.auth import Principal, admin_only, can_see, need_role, role_in, staff_only, visible_profiles
from app.db import get_db
from app.models import ApiRequest, Check, Profile, ProfileAccess, ProfileKey, Rule, Template, User
from app.services import audit, instructions, profiles as svc, purge, usage
from app.services.checks import DOC_TYPES, iso

router = APIRouter(prefix="/v1/profiles", tags=["profiles"])


class ProfileIn(BaseModel):
    name: str = Field(min_length=1, max_length=191)
    slug: Optional[str] = Field(None, description="Short id, e.g. kyc. Made from the name when empty. Cannot change later.")
    preset: Optional[str] = Field(None, description="Template to start from, e.g. kyc (see /v1/profiles/presets)")
    overrides: Optional[dict] = None
    access_users: Optional[list[str]] = Field(None, description="Usernames or user ids given access to this API")
    access_roles: Optional[dict[str, str]] = Field(None, description="{username: owner|reviewer|viewer}")


class ProfilePatch(BaseModel):
    name: Optional[str] = Field(None, min_length=1, max_length=191)
    overrides: Optional[dict] = Field(None, description="Replaces the profile's overrides ({} = follow the defaults)")
    access_users: Optional[list[str]] = Field(None, description="Replaces which users have access to this API")
    access_roles: Optional[dict[str, str]] = Field(None, description="{username: owner|reviewer|viewer}")


class ApiRuleIn(BaseModel):
    kind: Literal["field", "prompt"] = "field"
    name: str = Field(max_length=191)
    doc_type: Optional[str] = None
    text: str = ""
    field: Optional[str] = None
    op: Optional[str] = None
    pattern: Optional[str] = Field(None, max_length=255)
    severity: Literal["fail", "warn", "note"] = "fail"
    created_by: Optional[str] = None


class KeyIn(BaseModel):
    label: Optional[str] = Field(None, max_length=191)


def _snapshot(db: Session, profile: Profile) -> dict:
    """What the activity log compares: the rules and settings (never the callback secret) and who has access."""
    settings = {k: v for k, v in (profile.overrides or {}).items() if k != "callback_secret"}
    return {"name": profile.name, "settings": settings, "access": svc.access_roles(db, profile)}


def _get(db: Session, slug: str, principal: Principal) -> Profile:
    profile = svc.by_slug(db, slug)
    if profile is None or not can_see(db, principal, profile.id):
        raise HTTPException(404, "Profile not found")
    return profile


@router.get("")
def list_profiles(db: Session = Depends(get_db), principal: Principal = Depends(staff_only)):
    since = usage.month_start()
    key_q = select(ProfileKey.profile_id, func.count())
    if not principal.is_admin and principal.user is not None:
        key_q = key_q.where(ProfileKey.user_id == principal.user.id)
    keys = dict(db.execute(key_q.group_by(ProfileKey.profile_id)).all())
    checks = dict(db.execute(select(Check.profile_id, func.count()).group_by(Check.profile_id)).all())
    month_checks = dict(db.execute(
        select(ApiRequest.profile_id, func.coalesce(func.sum(ApiRequest.units), 0))
        .where(ApiRequest.profile_id.is_not(None), ApiRequest.created_at >= since)
        .group_by(ApiRequest.profile_id)
    ).all())
    last_key = dict(db.execute(
        select(ProfileKey.profile_id, func.max(ProfileKey.last_used_at)).group_by(ProfileKey.profile_id)
    ).all())
    last_req = dict(db.execute(
        select(ApiRequest.profile_id, func.max(ApiRequest.created_at))
        .where(ApiRequest.profile_id.is_not(None))
        .group_by(ApiRequest.profile_id)
    ).all())
    last_check = dict(db.execute(
        select(Check.profile_id, func.max(Check.created_at))
        .where(Check.profile_id.is_not(None))
        .group_by(Check.profile_id)
    ).all())
    q = select(Profile).order_by(Profile.is_default.desc(), Profile.name)
    mine = visible_profiles(db, principal)
    if mine is not None:
        q = q.where(Profile.id.in_(mine))
    rows = db.scalars(q).all()
    users_by_id = dict(db.execute(select(User.id, User.username)).all()) if principal.is_admin else {}
    access_by_profile: dict[str, dict[str, str]] = {}
    if principal.is_admin:
        for pid, uid, role in db.execute(select(ProfileAccess.profile_id, ProfileAccess.user_id, ProfileAccess.role)).all():
            if uid in users_by_id:
                access_by_profile.setdefault(pid, {})[users_by_id[uid]] = role

    def _last_used(profile_id: str):
        times = [t for t in (last_key.get(profile_id), last_req.get(profile_id), last_check.get(profile_id)) if t]
        return iso(max(times)) if times else None

    def _access_roles(p: Profile) -> dict[str, str]:
        if not principal.is_admin:
            return {}
        roles = dict(access_by_profile.get(p.id, {}))
        if p.owner_id and p.owner_id in users_by_id:
            roles.setdefault(users_by_id[p.owner_id], "owner")
        return roles

    def _access_list(p: Profile) -> list[str]:
        return sorted(_access_roles(p))

    return {"items": [{
        "slug": p.slug,
        "name": p.name,
        "is_default": p.is_default,
        "keys": keys.get(p.id, 0),
        "owner": users_by_id.get(p.owner_id),
        "role": role_in(db, principal, p.id),
        "access_users": _access_list(p),
        "access_roles": _access_roles(p),
        "checks": checks.get(p.id, 0),
        "checks_this_month": int(month_checks.get(p.id, 0)),
        "last_used_at": _last_used(p.id),
        "changed": sorted(p.overrides or {}),
    } for p in rows]}


@router.get("/presets")
def presets(db: Session = Depends(get_db)):
    """The templates a new API can start from."""
    rows = db.scalars(select(Template).order_by(Template.name)).all()
    return {t.slug: {"name": t.name, "overrides": t.overrides} for t in rows}


@router.get("/rule-options")
def rule_options():
    """Field rule options for users adding rules to an assigned API."""
    return {
        "doc_types": DOC_TYPES,
        "fields": instructions.RULE_FIELDS,
        "ops": {k: {"help": v[0], "needs_value": v[1]} for k, v in instructions.OPS.items()},
        "severities": list(instructions.SEVERITIES),
    }


@router.post("", status_code=201)
def create_profile(body: ProfileIn, db: Session = Depends(get_db), principal: Principal = Depends(admin_only)):
    try:
        slug = svc.clean_slug(body.slug or body.name)
        if svc.by_slug(db, slug):
            raise ValueError(f"A profile '{slug}' already exists.")
        overrides = body.overrides
        if body.preset:
            template = svc.template_by_slug(db, body.preset)
            if template is None:
                raise ValueError(f"No template '{body.preset}'.")
            overrides = {**svc.copy_of(db, template), **(overrides or {})}
        profile = Profile(slug=slug, name=body.name.strip(), is_default=False, overrides=svc.validate(db, overrides),
                          owner_id=None)
        db.add(profile)
        db.flush()
        if body.access_users:
            svc.set_access(db, profile, body.access_users, body.access_roles)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc))
    db.commit()
    audit.record(db, principal, "project created", profile.slug, _snapshot(db, profile))
    return svc.describe(db, profile)


@router.get("/{slug}")
def get_profile(slug: str, db: Session = Depends(get_db), principal: Principal = Depends(staff_only)):
    return svc.describe(db, _get(db, slug, principal))


@router.put("/{slug}")
def update_profile(slug: str, body: ProfilePatch, db: Session = Depends(get_db),
                   principal: Principal = Depends(staff_only)):
    """A project's owner may change its rules and settings; its name and who has access are the superadmin's."""
    profile = _get(db, slug, principal)
    if not principal.is_admin:
        need_role(db, principal, profile.id, "owner")
        if body.name is not None or body.access_users is not None or body.access_roles is not None:
            raise HTTPException(403, "Only a superadmin can rename a project or change who has access.")
    if profile.is_default:
        raise HTTPException(422, "The default profile is the defaults themselves: change them in the Rules and Settings tabs.")
    before = _snapshot(db, profile)
    try:
        if body.overrides is not None:
            fresh = svc.validate(db, body.overrides)
            others = db.scalars(select(Rule.id).where(Rule.profile_id.is_not(None), Rule.profile_id != profile.id)).all()
            if set(others) & set(fresh.get("rules") or {}):
                raise ValueError("A rule of another project cannot be used here.")
            # the secret is never sent to the browser, so leaving it out of a save keeps it ("" removes it)
            kept = (profile.overrides or {}).get("callback_secret")
            if kept and "callback_secret" not in body.overrides:
                fresh["callback_secret"] = kept
            profile.overrides = fresh
        if body.name is not None:
            profile.name = body.name.strip()
        if body.access_users is not None:
            svc.set_access(db, profile, body.access_users, body.access_roles)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc))
    db.commit()
    after = _snapshot(db, profile)
    changed = [k for k in after if after[k] != before[k]]
    if changed or "callback_secret" in (body.overrides or {}):
        audit.record(db, principal, "project changed", profile.slug,
                     {"before": {k: before[k] for k in changed}, "after": {k: after[k] for k in changed}})
    return svc.describe(db, profile)


@router.delete("/{slug}")
def delete_profile(slug: str, with_checks: bool = False, db: Session = Depends(get_db),
                   principal: Principal = Depends(admin_only)):
    """with_checks also deletes every check of the project, with the images. It cannot be undone."""
    profile = _get(db, slug, principal)
    if profile.is_default:
        raise HTTPException(409, "The default profile cannot be deleted.")
    n = db.scalar(select(func.count()).select_from(Check).where(Check.profile_id == profile.id)) or 0
    if n and not with_checks:
        raise HTTPException(409, f"This profile has {n} check(s). Delete them first, or send with_checks=true.")
    try:
        removed = purge.delete_project(db, profile)
    except purge.Busy as exc:
        raise HTTPException(409, str(exc))
    audit.record(db, principal, "project deleted", slug, {"checks": removed})
    return {"deleted": True, "checks": removed}


@router.post("/{slug}/rules", status_code=201)
def add_profile_rule(slug: str, body: ApiRuleIn, db: Session = Depends(get_db),
                     principal: Principal = Depends(staff_only)):
    """Add a field rule scoped to this API only (available to users with access and superadmins)."""
    profile = _get(db, slug, principal)
    if profile.is_default and not principal.is_admin:
        raise HTTPException(403, "Only a superadmin can add rules to the default profile.")
    need_role(db, principal, profile.id, "owner")
    who = principal.user.username if principal.user else body.created_by
    try:
        rule = svc.add_profile_rule(db, profile, body.model_dump(), created_by=who)
    except ValueError as exc:
        db.rollback()
        raise HTTPException(422, str(exc))
    db.commit()
    audit.record(db, principal, "project rule added", profile.slug,
                 {"name": rule.name, "text": rule.text, "field": rule.field, "op": rule.op, "pattern": rule.pattern})
    return {"rule": instructions.serialize(rule), "profile": svc.describe(db, profile)}


@router.delete("/{slug}/rules/{rule_id}")
def delete_profile_rule(slug: str, rule_id: str, db: Session = Depends(get_db),
                        principal: Principal = Depends(staff_only)):
    profile = _get(db, slug, principal)
    need_role(db, principal, profile.id, "owner")
    name = db.scalar(select(Rule.name).where(Rule.id == rule_id))
    try:
        svc.remove_profile_rule(db, profile, rule_id)
    except ValueError as exc:
        raise HTTPException(404, str(exc))
    db.commit()
    audit.record(db, principal, "project rule deleted", profile.slug, {"name": name})
    return {"deleted": True}


@router.get("/{slug}/keys")
def list_keys(slug: str, db: Session = Depends(get_db), principal: Principal = Depends(staff_only)):
    profile = _get(db, slug, principal)
    q = select(ProfileKey).where(ProfileKey.profile_id == profile.id)
    if not principal.is_admin and principal.user is not None:
        q = q.where(ProfileKey.user_id == principal.user.id)
    rows = db.scalars(q.order_by(ProfileKey.created_at)).all()
    return {"items": [{"id": k.id, "prefix": k.prefix, "label": k.label, "created_by": k.created_by,
                       "created_at": iso(k.created_at), "last_used_at": iso(k.last_used_at)} for k in rows]}


@router.post("/{slug}/keys", status_code=201)
def create_key(slug: str, body: KeyIn, db: Session = Depends(get_db), principal: Principal = Depends(staff_only)):
    """The key is in this answer only: it cannot be shown again."""
    profile = _get(db, slug, principal)
    need_role(db, principal, profile.id, "owner")
    row, plain = svc.create_key(db, profile, body.label, user=principal.user)
    audit.record(db, principal, "key created", profile.slug, {"prefix": row.prefix, "label": row.label})
    return {"id": row.id, "key": plain, "prefix": row.prefix, "label": row.label, "created_by": row.created_by,
            "created_at": iso(row.created_at), "last_used_at": iso(row.last_used_at),
            "note": "Copy it now. Only its hash is stored."}


@router.patch("/{slug}/keys/{key_id}")
def update_key_label(slug: str, key_id: str, body: KeyIn, db: Session = Depends(get_db),
                     principal: Principal = Depends(staff_only)):
    profile = _get(db, slug, principal)
    need_role(db, principal, profile.id, "owner")
    row = db.get(ProfileKey, key_id)
    if row is None or row.profile_id != profile.id or (not principal.is_admin and principal.user is not None and row.user_id != principal.user.id):
        raise HTTPException(404, "Key not found")
    row.label = (body.label or "").strip()[:191] or None
    db.commit()
    return {"id": row.id, "prefix": row.prefix, "label": row.label, "created_by": row.created_by,
            "created_at": iso(row.created_at), "last_used_at": iso(row.last_used_at)}


@router.delete("/{slug}/keys/{key_id}")
def delete_key(slug: str, key_id: str, db: Session = Depends(get_db), principal: Principal = Depends(staff_only)):
    profile = _get(db, slug, principal)
    need_role(db, principal, profile.id, "owner")
    row = db.get(ProfileKey, key_id)
    if row is None or row.profile_id != profile.id or (not principal.is_admin and principal.user is not None and row.user_id != principal.user.id):
        raise HTTPException(404, "Key not found")
    prefix = row.prefix
    db.delete(row)
    db.commit()
    audit.record(db, principal, "key deleted", profile.slug, {"prefix": prefix})
    return {"deleted": True}
