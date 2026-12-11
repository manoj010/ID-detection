"""Who changed what. Written after the change has been saved; there is no way to edit or delete an entry."""

from __future__ import annotations

from contextvars import ContextVar

from sqlalchemy.orm import Session

from app.models import AuditEvent

address: ContextVar[str | None] = ContextVar("audit_address", default=None)  # set per request in app.main


def _name(who) -> str:
    """who: a Principal, a User, or a plain name such as "system"."""
    if isinstance(who, str):
        return who
    if who is None:
        return "someone not signed in"
    if hasattr(who, "username"):
        return who.username
    if who.user is not None:
        return who.user.username
    return f"key of {who.profile.slug}" if who.profile is not None else "main API key"


def record(db: Session, who, action: str, target: str = "", detail: dict | None = None) -> None:
    """Never put secrets or the text of a document in detail."""
    db.add(AuditEvent(actor=_name(who)[:191], action=action, target=(target or "")[:191], detail=detail, address=address.get()))
    db.commit()
