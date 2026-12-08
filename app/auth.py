"""Optional API key. Off when API_KEY is empty on 127.0.0.1; required on every /v1 route when set.

Listening on the network without a key would let anyone read customers' documents, so in
that case a key is generated once, kept in STORAGE_DIR/api_key.txt and printed at start-up.
"""

import hmac
import logging
import os
import secrets

from fastapi import Header, HTTPException, status

from app.config import Settings, get_settings

log = logging.getLogger("id-verify")

LOOPBACK = {"127.0.0.1", "localhost", "::1"}


def require_key(x_api_key: str | None = Header(default=None)) -> None:
    expected = get_settings().api_key
    if not expected:
        return
    if not x_api_key or not hmac.compare_digest(x_api_key, expected):
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Missing or invalid X-API-Key")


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
