import hmac

from fastapi import Header, HTTPException, status

from app.config import get_settings


def _matches(given: str | None, expected: str) -> bool:
    return bool(expected) and bool(given) and hmac.compare_digest(given, expected)


def require_client(x_api_key: str | None = Header(default=None)) -> str:
    """Client (LianInbox) or admin key. Returns who called."""
    s = get_settings()
    if _matches(x_api_key, s.admin_api_key):
        return "admin"
    if _matches(x_api_key, s.client_api_key):
        return "client"
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing or invalid X-API-Key")


def require_admin(x_api_key: str | None = Header(default=None)) -> str:
    if _matches(x_api_key, get_settings().admin_api_key):
        return "admin"
    raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Admin key required")
