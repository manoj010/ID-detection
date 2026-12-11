"""Plans, the monthly allowance and the request log.

A month is a calendar month in Nepal (UTC+5:45); the database keeps UTC.
"""

from __future__ import annotations

import threading
import time
from collections import deque
from contextlib import contextmanager
from datetime import datetime, timedelta

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import ApiRequest, Plan, Profile, User, utcnow

NEPAL = timedelta(hours=5, minutes=45)
_lock = threading.Lock()  # one process: stops parallel requests all passing the same last unit
_recent: dict[str, deque] = {}  # account id -> when each document of the last minute was sent


def _too_fast(owner_id: str, units: int) -> str | None:
    """Call under _lock. Counts the documents when it lets them through."""
    limit = get_settings().checks_per_minute
    if limit <= 0:
        return None
    now = time.monotonic()
    sent = _recent.setdefault(owner_id, deque())
    while sent and now - sent[0] >= 60:
        sent.popleft()
    if sent and len(sent) + units > limit:  # a batch bigger than the limit still goes through on its own
        return f"Too many checks at once: at most {limit} a minute. Try again shortly."
    sent.extend([now] * units)
    return None


def month_start(now: datetime | None = None) -> datetime:
    local = (now or utcnow()) + NEPAL
    return datetime(local.year, local.month, 1) - NEPAL


def used(db: Session, user_id: str) -> int:
    return int(db.scalar(select(func.coalesce(func.sum(ApiRequest.units), 0))
                         .where(ApiRequest.owner_id == user_id, ApiRequest.created_at >= month_start())) or 0)


def assign(user: User, plan: Plan | None) -> None:
    """Copy the plan's limits onto the user; a plan with trial days ends that long from now."""
    user.plan_id = plan.id if plan else None
    user.plan_name = plan.name if plan else None
    user.monthly_checks = plan.monthly_checks if plan else None
    user.max_apis = plan.max_apis if plan else None
    user.expires_at = utcnow() + timedelta(days=plan.trial_days) if plan and plan.trial_days else None


def _refusal(db: Session, owner: User, units: int) -> tuple[int, str] | None:
    if owner.expires_at and owner.expires_at < utcnow():
        return 403, "This account's plan has ended. Ask the administrator to renew it."
    if owner.monthly_checks is not None:
        spent = used(db, owner.id)
        if spent + units > owner.monthly_checks:
            return 429, f"Monthly limit reached: {spent} of {owner.monthly_checks} checks used."
    return None


@contextmanager
def metered(db: Session, profile: Profile, source: str, units: int, status: int = 201,
            actor: User | None = None, key_user_id: str | None = None):
    """Reserve the units against the acting user's (or key owner's) allowance and log the call. A call that is
    refused, here or inside the block, is logged with the reason and costs nothing."""
    with _lock:
        if actor is not None and actor.role != "superadmin":
            owner = actor
        elif key_user_id is not None:
            owner = db.get(User, key_user_id)
            if owner is not None and owner.role == "superadmin":
                owner = None
        else:
            owner = db.get(User, profile.owner_id) if profile.owner_id else None
        limits = get_settings().limits_enabled
        refused = _refusal(db, owner, units) if owner and limits else None
        if limits and owner and not refused and not (actor is not None and actor.role == "superadmin"):
            if message := _too_fast(owner.id, units):
                refused = 429, message
        row = ApiRequest(owner_id=owner.id if owner else profile.owner_id, profile_id=profile.id,
                         profile_slug=profile.slug, source=source,
                         units=0 if refused else units, status_code=refused[0] if refused else status,
                         error=refused[1] if refused else None)
        db.add(row)
        db.commit()
    if refused:
        raise HTTPException(*refused)
    try:
        yield
    except Exception as exc:
        db.rollback()
        known = isinstance(exc, HTTPException)
        row.units = 0
        row.status_code = exc.status_code if known else 500
        row.error = str(exc.detail if known else "The server failed.")[:255]
        db.add(row)
        db.commit()
        raise
