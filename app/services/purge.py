"""Deleting checks, projects and accounts together with everything stored for them."""

from __future__ import annotations

import logging
import threading
from datetime import timedelta

from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app import storage
from app.config import get_settings
from app.db import session_factory
from app.models import Check, EmailToken, Profile, ProfileAccess, ProfileKey, Rule, SelfieSession, TrainingSample, User, UserSession, utcnow
from app.services import audit

log = logging.getLogger(__name__)

BATCH = 500


class Busy(RuntimeError):
    pass


def _unlink_unused(db: Session, column, paths: set[str]) -> None:
    """Files are named after their content, so another row may point at the same one."""
    for path in paths:
        if path and not db.scalar(select(column).where(column == path).limit(1)):
            storage.absolute(path).unlink(missing_ok=True)


def delete_checks(db: Session, checks: list[Check], samples: bool = False) -> int:
    """Rows and files. Training copies made from them stay unless `samples`. Commits."""
    ids = [c.id for c in checks]
    if not ids:
        return 0
    images, crops = {c.image_path for c in checks}, {c.face_crop_path for c in checks}
    copies: set[str] = set()
    if samples:
        copies = set(db.scalars(select(TrainingSample.image_path).where(TrainingSample.check_id.in_(ids))).all())
        db.execute(delete(TrainingSample).where(TrainingSample.check_id.in_(ids)))
    else:
        db.execute(update(TrainingSample).where(TrainingSample.check_id.in_(ids)).values(check_id=None))
    db.execute(delete(SelfieSession).where(SelfieSession.selfie_check_id.in_(ids)))
    db.execute(delete(Check).where(Check.id.in_(ids)))
    db.commit()
    _unlink_unused(db, Check.image_path, images)
    _unlink_unused(db, Check.face_crop_path, crops)
    _unlink_unused(db, TrainingSample.image_path, copies)
    return len(ids)


def _running(db: Session, profile_id: str) -> bool:
    return bool(db.scalar(select(Check.id).where(Check.profile_id == profile_id, Check.status == "processing").limit(1)))


def delete_project(db: Session, profile: Profile) -> int:
    """The project, its keys, rules, access, checks, images and training copies. Returns the number of checks."""
    if _running(db, profile.id):
        raise Busy("Some checks of this project are still running. Try again when they have finished.")
    removed = 0
    while rows := db.scalars(select(Check).where(Check.profile_id == profile.id).limit(BATCH)).all():
        removed += delete_checks(db, list(rows), samples=True)
    for model in (ProfileAccess, Rule, ProfileKey, SelfieSession):
        db.execute(delete(model).where(model.profile_id == profile.id))
    db.delete(profile)
    db.commit()
    return removed


def delete_user(db: Session, user: User) -> dict:
    """The account and the projects only they are in. A project others share stays, with one of them as owner."""
    mine = set(db.scalars(select(ProfileAccess.profile_id).where(ProfileAccess.user_id == user.id)).all())
    mine |= set(db.scalars(select(Profile.id).where(Profile.owner_id == user.id)).all())
    alone, shared = [], []
    for profile in db.scalars(select(Profile).where(Profile.id.in_(mine), Profile.is_default.is_(False))).all():
        others = db.scalars(select(ProfileAccess).where(ProfileAccess.profile_id == profile.id,
                                                        ProfileAccess.user_id != user.id)).all()
        (shared if others else alone).append((profile, others))
    if any(_running(db, profile.id) for profile, _ in alone):  # refuse before anything is deleted
        raise Busy("Some checks of this user's projects are still running. Try again when they have finished.")
    projects, checks = [], 0
    for profile, _ in alone:
        projects.append(profile.slug)
        checks += delete_project(db, profile)
    for profile, others in shared:
        heir = next((a for a in others if a.role == "owner"), others[0])
        heir.role = "owner"
        if profile.owner_id == user.id:
            profile.owner_id = heir.user_id
    db.execute(update(Profile).where(Profile.owner_id == user.id).values(owner_id=None))
    for model in (ProfileAccess, ProfileKey, UserSession, EmailToken):
        db.execute(delete(model).where(model.user_id == user.id))
    db.delete(user)
    db.commit()
    return {"projects": projects, "checks": checks}


# ── Old documents ────────────────────────────────────────────────────────

def purge_old(db: Session) -> int:
    """Delete checks older than RETENTION_DAYS (0 = keep for ever). Training copies approved by staff stay."""
    days = get_settings().retention_days
    if days <= 0:
        return 0
    before, removed = utcnow() - timedelta(days=days), 0
    q = select(Check).where(Check.created_at < before, Check.status != "processing").limit(BATCH)
    while rows := db.scalars(q).all():
        removed += delete_checks(db, list(rows))
    db.execute(delete(SelfieSession).where(SelfieSession.created_at < before))  # links never used
    db.commit()
    if removed:
        audit.record(db, "system", "old checks deleted", detail={"checks": removed, "older_than_days": days})
        log.info("Deleted %d checks older than %d days", removed, days)
    return removed


def start_hourly(stop: threading.Event) -> None:
    def loop():
        wait = 60  # not at once: let start-up finish
        while not stop.wait(wait):
            wait = 3600
            try:
                with session_factory()() as db:
                    purge_old(db)
            except Exception:
                log.exception("Deleting old checks failed")

    threading.Thread(target=loop, daemon=True, name="retention").start()
