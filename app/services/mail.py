"""Email: confirming a new address and resetting a forgotten password. Off until SMTP_HOST and PUBLIC_URL are set.

Links are built from PUBLIC_URL, never from the request, so a forged Host header cannot redirect them."""

from __future__ import annotations

import hashlib
import logging
import secrets
import smtplib
import ssl
import threading
from datetime import timedelta
from email.message import EmailMessage

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import EmailToken, User, utcnow

log = logging.getLogger(__name__)

HOURS = {"verify": 48, "reset": 1}


def enabled() -> bool:
    s = get_settings()
    return bool(s.smtp_host and s.public_url)


def send(to: str, subject: str, body: str) -> None:
    """Raises if the mail server refuses or cannot be reached."""
    s = get_settings()
    message = EmailMessage()
    message["From"], message["To"], message["Subject"] = s.smtp_from or s.smtp_user, to, subject
    message.set_content(body)
    context = ssl.create_default_context()
    if s.smtp_security == "ssl":
        server = smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=20, context=context)
    else:
        server = smtplib.SMTP(s.smtp_host, s.smtp_port, timeout=20)
    with server:
        if s.smtp_security == "starttls":
            server.starttls(context=context)
        if s.smtp_user:
            server.login(s.smtp_user, s.smtp_password)
        server.send_message(message)


def _send_later(to: str, subject: str, body: str) -> None:
    def run():
        try:
            send(to, subject, body)
        except Exception as exc:
            log.warning("Email to %s failed: %s", to, exc)

    threading.Thread(target=run, daemon=True).start()


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def send_link(db: Session, user: User, kind: str) -> None:
    """A new one-use link; earlier ones of the same kind stop working."""
    token = secrets.token_urlsafe(32)
    db.execute(delete(EmailToken).where(EmailToken.user_id == user.id, EmailToken.kind == kind))
    db.add(EmailToken(token_hash=_hash(token), user_id=user.id, kind=kind, expires_at=utcnow() + timedelta(hours=HOURS[kind])))
    db.commit()
    link = f"{get_settings().public_url.rstrip('/')}/#{kind}={token}"  # after '#': not written to server logs
    subject, what = (("Confirm your email for ID Verify", "confirm your email address") if kind == "verify"
                     else ("Reset your ID Verify password", "choose a new password"))
    _send_later(user.username, subject,
                f"Open this link to {what}:\n\n{link}\n\nIt works once, within {HOURS[kind]} hour(s). "
                "If you did not ask for this, ignore this email.\n")


def user_of(db: Session, token: str, kind: str) -> User | None:
    """Whose link this is, without using it up."""
    row = db.get(EmailToken, _hash(token))
    if row is None or row.kind != kind or row.expires_at < utcnow():
        return None
    return db.get(User, row.user_id)


def spend(db: Session, token: str) -> None:
    db.execute(delete(EmailToken).where(EmailToken.token_hash == _hash(token)))
    db.commit()
