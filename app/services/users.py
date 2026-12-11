"""People who sign in to the admin UI. Passwords are kept as scrypt hashes, sessions as token hashes."""

from __future__ import annotations

import hashlib
import hmac
import logging
import secrets
import time
from datetime import timedelta

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import User, UserSession, utcnow

log = logging.getLogger("id-verify")

ROLES = ("superadmin", "user")  # superadmin: everything. user: check, review and customers.
SESSION_DAYS = 7
MIN_PASSWORD = 8
DEFAULT_USERNAME = "superadmin@example.com"
DEFAULT_PASSWORD = "password"
MAX_FAILURES, FAILURE_WINDOW = 5, 300  # wrong passwords for one name from one address, per 5 minutes
# any name, from one address. High, because behind a proxy or Docker many people can share an address
MAX_ADDRESS_FAILURES = 50

_failures: dict[str, list[float]] = {}


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.scrypt(password.encode(), salt=salt, n=2**14, r=8, p=1)
    return f"{salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    salt = stored.split("$", 1)[0]
    return hmac.compare_digest(hash_password(password, bytes.fromhex(salt)), stored)


def has_default_password(user: User) -> bool:
    return check_password(DEFAULT_PASSWORD, user.password_hash)


def seed_superadmin(db: Session) -> None:
    """The first account, only while there are no accounts at all."""
    if db.scalar(select(func.count()).select_from(User)):
        return
    db.add(User(username=DEFAULT_USERNAME, password_hash=hash_password(DEFAULT_PASSWORD), role="superadmin"))
    db.commit()
    log.warning("Created the first account '%s' with the default password. Change it under My account.", DEFAULT_USERNAME)


def by_name(db: Session, username: str) -> User | None:
    return db.scalars(select(User).where(User.username == username.strip().lower())).first()


def validate_new_password(password: str) -> None:
    if len(password) < MIN_PASSWORD:
        raise ValueError(f"The password needs at least {MIN_PASSWORD} characters.")
    if password == DEFAULT_PASSWORD:
        raise ValueError("Pick a password other than the default.")


def create(db: Session, username: str, password: str, role: str, full_name: str | None) -> User:
    username = username.strip().lower()
    if not 3 <= len(username) <= 64 or not all(c.isalnum() or c in "._-@" for c in username):
        raise ValueError("An email or username is 3 to 64 characters (letters, digits, dots, dashes, underscores or @).")
    if role not in ROLES:
        raise ValueError("role must be " + " or ".join(ROLES) + ".")
    if by_name(db, username):
        raise ValueError(f"A user '{username}' already exists.")
    validate_new_password(password)
    user = User(username=username, password_hash=hash_password(password), role=role,
                full_name=(full_name or "").strip()[:191] or None)
    db.add(user)
    db.commit()
    return user


def set_password(db: Session, user: User, password: str, keep_session: str | None = None) -> None:
    """Also signs the user out everywhere else."""
    validate_new_password(password)
    user.password_hash = hash_password(password)
    user.must_change_password = False
    end_sessions(db, user, keep_session)


# ── Sessions ─────────────────────────────────────────────────────────────

def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def too_many_failures(who: str, limit: int = MAX_FAILURES) -> bool:
    recent = [t for t in _failures.get(who, []) if time.monotonic() - t < FAILURE_WINDOW]
    if recent:
        _failures[who] = recent
    else:
        _failures.pop(who, None)  # the names come from strangers: do not keep them for ever
    return len(recent) >= limit


def count_attempt(who: str) -> None:
    _failures.setdefault(who, []).append(time.monotonic())


def login(db: Session, username: str, password: str, who: str) -> tuple[User, str] | None:
    user = by_name(db, username)
    if user is None or not check_password(password, user.password_hash):
        _failures.setdefault(who, []).append(time.monotonic())
        return None
    _failures.pop(who, None)
    if password == DEFAULT_PASSWORD and get_settings().host not in ("127.0.0.1", "localhost", "::1"):
        user.must_change_password = True  # anyone who can reach the server knows it
    token = secrets.token_urlsafe(32)
    db.execute(delete(UserSession).where(UserSession.expires_at < utcnow()))
    db.add(UserSession(token_hash=_token_hash(token), user_id=user.id, expires_at=utcnow() + timedelta(days=SESSION_DAYS)))
    db.commit()
    return user, token


def session_user(db: Session, token: str | None) -> User | None:
    if not token:
        return None
    row = db.get(UserSession, _token_hash(token))
    if row is None or row.expires_at < utcnow():
        return None
    return db.get(User, row.user_id)


def logout(db: Session, token: str | None) -> None:
    if token:
        db.execute(delete(UserSession).where(UserSession.token_hash == _token_hash(token)))
        db.commit()


def end_sessions(db: Session, user: User, keep: str | None = None) -> None:
    q = delete(UserSession).where(UserSession.user_id == user.id)
    if keep:
        q = q.where(UserSession.token_hash != _token_hash(keep))
    db.execute(q)
    db.commit()
