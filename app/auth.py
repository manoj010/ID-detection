"""Optional API key. Off when API_KEY is empty on 127.0.0.1; required on every /v1 route when set.

Listening on the network without a key would let anyone read customers' documents, so in
that case a key is generated once, kept in STORAGE_DIR/api_key.txt and printed at start-up.
"""

import hmac
import logging
import os
import secrets

from dataclasses import dataclass

from fastapi import Cookie, Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_db
from app.models import Profile, ProfileAccess, User
from app.services import profiles, users

log = logging.getLogger("id-verify")

LOOPBACK = {"127.0.0.1", "localhost", "::1"}


COOKIE = "idv_session"


@dataclass
class Principal:
    """Who is calling. profile is set for a profile's own key (it sees only that profile's checks); user for
    someone signed in. Neither is the admin (the main API_KEY, or nothing when login is switched off)."""
    profile: Profile | None = None
    user: User | None = None

    @property
    def is_admin(self) -> bool:
        return self.profile is None and (self.user is None or self.user.role == "superadmin")


def visible_profiles(db: Session, principal: Principal) -> list[str] | None:
    """The ids of the APIs (profiles) this caller may see, with their checks and customers. None = all."""
    if principal.is_admin:
        return None
    if principal.profile is not None:
        return [principal.profile.id]
    owned = set(db.scalars(select(Profile.id).where(Profile.owner_id == principal.user.id)).all())
    shared = set(db.scalars(select(ProfileAccess.profile_id).where(ProfileAccess.user_id == principal.user.id)).all())
    return list(owned | shared)


def can_see(db: Session, principal: Principal, profile_id: str | None) -> bool:
    ids = visible_profiles(db, principal)
    return ids is None or profile_id in ids


ROLES = ("viewer", "reviewer", "owner")  # each can do what the ones before it can


def role_in(db: Session, principal: Principal, profile_id: str | None) -> str:
    """A signed-in user's role in a project. The superadmin and keys are not limited by roles."""
    if principal.is_admin or principal.profile is not None:
        return "owner"
    row = db.get(ProfileAccess, (profile_id, principal.user.id)) if profile_id else None
    if row is not None:
        return row.role
    owner = db.scalar(select(Profile.owner_id).where(Profile.id == profile_id))
    return "owner" if owner == principal.user.id else "viewer"


def need_role(db: Session, principal: Principal, profile_id: str | None, role: str) -> None:
    if ROLES.index(role_in(db, principal, profile_id)) < ROLES.index(role):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Your role in this project does not allow this. It needs {role} access.")


def require_key(request: Request, x_api_key: str | None = Header(default=None), idv_session: str | None = Cookie(default=None),
                db: Session = Depends(get_db)) -> Principal:
    profile = profiles.resolve_key(db, x_api_key)  # a profile's key always means that profile
    if profile is not None:
        return Principal(profile)
    s = get_settings()
    if x_api_key and s.api_key and hmac.compare_digest(x_api_key, s.api_key):
        return Principal()
    user = users.session_user(db, idv_session)
    if user is not None:
        if user.must_change_password and not request.url.path.startswith("/v1/auth/"):
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Change your password first, under My account.")
        return Principal(user=user)
    if not s.login_required and not s.api_key:
        return Principal()
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Sign in, or send a valid X-API-Key")


def staff_only(principal: Principal = Depends(require_key)) -> Principal:
    """For people of this organisation (any signed-in user): a profile key is not enough."""
    if principal.profile is not None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This key belongs to a profile and cannot do that.")
    return principal


def admin_only(principal: Principal = Depends(staff_only)) -> Principal:
    """For routes that change settings, rules, training, users or data."""
    if not principal.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only a superadmin can do that.")
    return principal


def open_to_network_without_key(host: str, api_key: str, allow_open: bool) -> bool:
    return host not in LOOPBACK and not api_key and not allow_open


def ensure_api_key(s: Settings) -> str | None:
    """Give the server a key when it listens on the network without one. Returns the key it set."""
    if not open_to_network_without_key(s.host, s.api_key, s.allow_open_access):
        return None
    path = s.storage_dir / "api_key.txt"
    if path.exists() and path.read_text(encoding="utf-8").strip():
        key = path.read_text(encoding="utf-8").strip()
    else:
        key = secrets.token_hex(24)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(key + "\n", encoding="utf-8")
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass
    s.api_key = key
    log.warning(
        "No API_KEY set and listening on %s, so this generated key is required (X-API-Key header, "
        "and the UI asks for it): %s  (kept in %s; set API_KEY to choose your own)", s.host, key, path,
    )
    return key
