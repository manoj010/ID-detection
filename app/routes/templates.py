"""Templates the super admin keeps; users start an API from one (admin only)."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Principal, require_key
from app.db import get_db
from app.models import Profile, Template
from app.routes.profiles import ProfileIn, ProfilePatch
from app.services import audit, profiles as svc
from app.services.checks import iso

router = APIRouter(prefix="/v1/templates", tags=["templates"])


def _get(db: Session, slug: str) -> Template:
    template = svc.template_by_slug(db, slug)
    if template is None:
        raise HTTPException(404, "Template not found")
    return template


def _describe(db: Session, t: Template) -> dict:
    """The same shape as an API, so the same editor shows both."""
    return svc.describe(db, Profile(slug=t.slug, name=t.name, is_default=False, overrides=t.overrides))


def _clean(db: Session, overrides: dict | None) -> dict:
    out = svc.validate(db, overrides)
    if "callback_secret" in out:
        raise ValueError("A template cannot hold a callback secret: every API made from it would share it.")
    return out


@router.get("")
def list_templates(db: Session = Depends(get_db)):
    rows = db.scalars(select(Template).order_by(Template.name)).all()
    return {"items": [{"slug": t.slug, "name": t.name, "changed": sorted(t.overrides or {}),
                       "updated_at": iso(t.updated_at)} for t in rows]}


@router.post("", status_code=201)
def create_template(body: ProfileIn, db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    try:
        slug = svc.clean_slug(body.slug or body.name)
        if svc.template_by_slug(db, slug):
            raise ValueError(f"A template '{slug}' already exists.")
        overrides = body.overrides
        if body.preset:
            overrides = {**svc.copy_of(db, _get(db, body.preset)), **(overrides or {})}
        template = Template(slug=slug, name=body.name.strip(), overrides=_clean(db, overrides))
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    db.add(template)
    db.commit()
    audit.record(db, principal, "template created", template.slug)
    return _describe(db, template)


@router.get("/{slug}")
def get_template(slug: str, db: Session = Depends(get_db)):
    return _describe(db, _get(db, slug))


@router.put("/{slug}")
def update_template(slug: str, body: ProfilePatch, db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    template = _get(db, slug)
    if body.overrides is not None:
        try:
            template.overrides = _clean(db, body.overrides)
        except ValueError as exc:
            raise HTTPException(422, str(exc))
    if body.name is not None:
        template.name = body.name.strip()
    db.commit()
    audit.record(db, principal, "template changed", slug)
    return _describe(db, template)


@router.delete("/{slug}")
def delete_template(slug: str, db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    db.delete(_get(db, slug))
    db.commit()
    audit.record(db, principal, "template deleted", slug)
    return {"deleted": True}
