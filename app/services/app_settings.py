"""Settings you can change in the web UI (Settings tab) instead of editing .env.

A value saved here is stored in the database and overrides the same name in .env / the environment.
"Reset" removes it, so the .env value applies again. Only settings that take effect straight away are
listed; the rest (database, port, storage folders, model files, face model) need a restart.
"""

from __future__ import annotations

import logging
from urllib.parse import urlparse

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.models import Setting

log = logging.getLogger(__name__)

# key -> (group, label, type, help). types: str, secret, bool, int, float
EDITABLE: dict[str, tuple[str, str, str, str]] = {
    "docshield_enabled": ("Text and content check", "Use this check", "bool", "Off = skipped; checks then lean on the other engines and rules."),
    "docshield_base_url": ("Text and content check", "Server URL", "url", "The OpenAI-compatible server (LM Studio), e.g. https://your-name.ngrok-free.dev or http://host:1234"),
    "docshield_api_key": ("Text and content check", "API key / token", "secret", "Sent as a bearer token. Leave blank to keep the saved one."),
    "docshield_model": ("Text and content check", "Model name", "str", "As LM Studio shows it, e.g. model-name@q8_0"),
    "docshield_auth_header": ("Text and content check", "Auth header name", "str", "Usually Authorization"),
    "docshield_auth_scheme": ("Text and content check", "Auth scheme", "str", "Usually Bearer; empty sends the key as is."),
    "docshield_temperature": ("Text and content check", "Temperature", "float", "0 to 2. Lower is steadier."),
    "docshield_timeout": ("Text and content check", "Timeout (seconds)", "float", "How long to wait for an answer. It takes 25-40 s on a good graphics card, several minutes on a slow one."),
    "docshield_structured": ("Text and content check", "Structured output", "bool", "Ask for a JSON schema answer. Turn off if the server rejects it."),
    "docshield_probe_seconds": ("Text and content check", "Health test every (seconds)", "int", "How often the status bar sends a real test request."),
    "ocr_enabled": ("Text reader (second reader / OCR)", "Use the text reader", "bool", "A second vision model (for example a Qwen VL) reads the card's text next to the text check. The two are compared field by field; disagreements go to review."),
    "ocr_base_url": ("Text reader (second reader / OCR)", "Server URL", "url", "Leave empty to use the text check server (LM Studio can serve both models)."),
    "ocr_api_key": ("Text reader (second reader / OCR)", "API key / token", "secret", "Leave blank to keep the saved one; with none saved, the text check key is used."),
    "ocr_model": ("Text reader (second reader / OCR)", "Model name", "str", "As LM Studio shows it. Must be a vision model, e.g. a Qwen VL."),
    "ocr_prefer": ("Text reader (second reader / OCR)", "When they disagree, use the value from", "choice:ocr,docshield", "The text reader (ocr) or the text check. A date that is not a real B.S. date, or does not match the A.D. date, always loses."),
    "ocr_timeout": ("Text reader (second reader / OCR)", "Timeout (seconds)", "float", ""),
    "ocr_structured": ("Text reader (second reader / OCR)", "Structured output", "bool", "Ask for a JSON schema answer. Turn off if the server rejects it."),
    "docuguard_enabled": ("Image forgery check", "Use this check", "bool", ""),
    "face_enabled": ("Photo check (faces)", "Use this check", "bool", ""),
    "face_match_threshold": ("Photo check (faces)", "Same person at or above", "float", "Match % between two photos."),
    "face_match_threshold_aged": ("Photo check (faces)", "Same person, photos years apart", "float", "Lower bar when the photos are far apart in time."),
    "face_different_threshold": ("Photo check (faces)", "Different person below", "float", "Match % under which two photos are clearly different people."),
    "liveness_enabled": ("Selfie check", "Use the anti-spoofing check", "bool", "Off = selfies always go to review."),
    "liveness_threshold": ("Selfie check", "Live at or above (0-1)", "float", "How sure the anti-spoofing models must be that a selfie is a live person."),
    "signup_enabled": ("Accounts", "Allow public sign-up", "bool", "Anyone who can reach this server can make an account: a 7-day trial on the oldest plan and one project. Use HTTPS."),
    "checks_per_minute": ("Limits and old data", "Checks per minute, per account", "int", "How many documents one user or project key may send in a minute. 0 = no limit. The superadmin is not limited."),
    "retention_days": ("Limits and old data", "Delete checks after (days)", "int", "Older checks and their images are deleted for good, within an hour. Training copies stay. 0 = keep everything."),
    "public_url": ("Email", "Address of this server", "url", "As people open it, e.g. https://verify.example.com. Used in the links."),
    "smtp_host": ("Email", "Mail server (SMTP)", "str", "With this and the address above set, new accounts confirm their email and people can reset a forgotten password."),
    "smtp_port": ("Email", "Port", "int", "Usually 587 (STARTTLS) or 465 (SSL)."),
    "smtp_user": ("Email", "User name", "str", ""),
    "smtp_password": ("Email", "Password", "secret", "Leave blank to keep the saved one."),
    "smtp_from": ("Email", "From address", "str", "Empty = the user name."),
    "smtp_security": ("Email", "Encryption", "choice:starttls,ssl,none", ""),
    "duplicate_max_distance": ("Other", "Duplicate image distance (0-64)", "int", "At or below this the same document counts as sent before."),
    "max_upload_mb": ("Other", "Largest upload (MB)", "int", ""),
    "min_activate_val_acc": ("Other", "Trained model: minimum accuracy to go live (0-1)", "float", ""),
    "min_activate_samples": ("Other", "Trained model: minimum samples to go live", "int", ""),
}
SECRETS = {k for k, v in EDITABLE.items() if v[2] == "secret"}

# what .env / the environment gave, before any web override (read once, from a fresh Settings)
_env_defaults: dict | None = None


def env_defaults() -> dict:
    global _env_defaults
    if _env_defaults is None:
        fresh = Settings()
        _env_defaults = {k: getattr(fresh, k) for k in EDITABLE}
    return _env_defaults


def coerce(key: str, raw):
    """Turn what the UI sent into the setting's type, or raise ValueError with a message."""
    kind = EDITABLE[key][2]
    if kind == "bool":
        if isinstance(raw, bool):
            return raw
        if str(raw).strip().lower() in ("true", "1", "yes", "on"):
            return True
        if str(raw).strip().lower() in ("false", "0", "no", "off"):
            return False
        raise ValueError("must be on or off")
    if kind.startswith("choice:"):
        options = kind.split(":", 1)[1].split(",")
        if str(raw).strip() not in options:
            raise ValueError("must be one of: " + ", ".join(options))
        return str(raw).strip()
    if kind in ("str", "secret"):
        return str(raw).strip()
    if kind == "url":
        url = str(raw).strip().rstrip("/")
        if url and urlparse(url).scheme not in ("http", "https"):
            raise ValueError("must start with http:// or https://")
        return url
    try:
        num = int(raw) if kind == "int" else float(raw)
    except (TypeError, ValueError):
        raise ValueError("must be a number") from None
    if key == "docshield_temperature" and not 0 <= num <= 2:
        raise ValueError("must be between 0 and 2")
    if key.startswith("face_") and not -1 <= num <= 1:
        raise ValueError("must be between -1 and 1")
    if key in ("duplicate_max_distance",) and not 0 <= num <= 64:
        raise ValueError("must be between 0 and 64")
    if key in ("min_activate_val_acc", "liveness_threshold") and not 0 <= num <= 1:
        raise ValueError("must be between 0 and 1")
    if num < 0 or (key in ("docshield_timeout", "ocr_timeout", "max_upload_mb") and num <= 0):
        raise ValueError("must be greater than 0")
    return num


def apply(db: Session) -> dict:
    """Put the saved values onto the live settings (and the env values back for anything not saved)."""
    s = get_settings()
    saved = {r.key: r.value for r in db.scalars(select(Setting)).all() if r.key in EDITABLE}
    for key, default in env_defaults().items():
        value = default
        if key in saved:
            try:
                value = coerce(key, saved[key])
            except ValueError as exc:
                log.warning("Ignoring saved setting %s: %s", key, exc)
        setattr(s, key, value)
    return saved


def _mask(key: str, value) -> str | bool:
    return bool(value) if key in SECRETS else value


def listing(db: Session) -> dict:
    s = get_settings()
    saved = {r.key: r for r in db.scalars(select(Setting)).all()}
    items = []
    for key, (group, label, kind, help_) in EDITABLE.items():
        value, default = getattr(s, key), env_defaults()[key]
        items.append({
            "key": key, "group": group, "label": label, "type": "choice" if kind.startswith("choice:") else kind, "help": help_,
            "options": kind.split(":", 1)[1].split(",") if kind.startswith("choice:") else None,
            "value": "" if key in SECRETS else value,
            "is_set": bool(value) if key in SECRETS else None,
            "default": "" if key in SECRETS else default,
            "from_web": key in saved,
            "updated_by": saved[key].updated_by if key in saved else None,
        })
    return {"items": items}


def update(db: Session, values: dict, by: str | None) -> list[str]:
    """Validate everything first, then save. A blank secret means "keep the saved one"."""
    errors, clean = {}, {}
    for key, raw in values.items():
        if key not in EDITABLE:
            errors[key] = "not a setting you can change here"
            continue
        if key in SECRETS and (raw is None or str(raw).strip() == ""):
            continue
        try:
            clean[key] = coerce(key, raw)
        except ValueError as exc:
            errors[key] = str(exc)
    if errors:
        raise ValueError("; ".join(f"{EDITABLE[k][1] if k in EDITABLE else k}: {m}" for k, m in errors.items()))
    saved = {r.key: r for r in db.scalars(select(Setting)).all()}
    changed = []
    for key, value in clean.items():
        text = str(value).lower() if isinstance(value, bool) else str(value)
        if value == env_defaults()[key] and key not in saved:
            continue  # same as .env: nothing to override
        row = saved.get(key) or Setting(key=key)
        if row.value != text or key not in saved:
            changed.append(key)
        row.value, row.updated_by = text, by
        db.add(row)
    db.commit()
    apply(db)
    return changed


def reset(db: Session, key: str) -> None:
    row = db.get(Setting, key)
    if row:
        db.delete(row)
        db.commit()
    apply(db)
