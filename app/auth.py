"""Optional API key. Off when API_KEY is empty (localhost use); required on every /v1 route when set."""

import hmac

from fastapi import Header, HTTPException, status

from app.config import get_settings

LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def require_key(x_api_key: str | None = Header(default=None)) -> None:
    expected = get_settings().api_key
    if not expected:
        return
    if not x_api_key or not hmac.compare_digest(x_api_key, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing or invalid X-API-Key")


def open_to_network_without_key(host: str, api_key: str, allow_open: bool) -> bool:
    return host not in LOOPBACK and not api_key and not allow_open
