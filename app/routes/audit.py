"""The activity log (superadmin)."""

from typing import Optional

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import AuditEvent
from app.services.checks import iso

router = APIRouter(prefix="/v1/audit", tags=["audit"])


@router.get("")
def activity(q: Optional[str] = Query(None, max_length=100), limit: int = Query(100, ge=1, le=500),
             offset: int = Query(0, ge=0), db: Session = Depends(get_db)):
    """Newest first. q looks in who, what and on what."""
    stmt = select(AuditEvent)
    if q and q.strip():
        word = q.strip()
        stmt = stmt.where(or_(AuditEvent.actor.contains(word), AuditEvent.action.contains(word), AuditEvent.target.contains(word)))
    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    rows = db.scalars(stmt.order_by(AuditEvent.created_at.desc()).limit(limit).offset(offset)).all()
    return {"total": total, "items": [{"at": iso(e.created_at), "who": e.actor, "action": e.action, "target": e.target,
                                       "detail": e.detail, "address": e.address} for e in rows]}
