"""Settings you can change from the web UI (see app/services/app_settings.py)."""

import time
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.auth import Principal, require_key
from app.db import get_db
from app.engines import get_engines
from app.services import app_settings as svc
from app.services import audit, mail

router = APIRouter(prefix="/v1/settings", tags=["settings"])


class SettingsIn(BaseModel):
    values: dict = Field(description="{setting name: new value}. A blank secret keeps the saved one.")
    updated_by: Optional[str] = None


@router.get("")
def get_settings_list(db: Session = Depends(get_db)):
    return svc.listing(db)


@router.put("")
def save_settings(body: SettingsIn, db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    try:
        changed = svc.update(db, body.values, body.updated_by)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if any(k.startswith("docshield_") for k in changed):
        get_engines().docshield.forget_probe()
    if changed:  # names only: some values are secrets
        audit.record(db, principal, "settings changed", detail={"settings": changed})
    return {"changed": changed, **svc.listing(db)}


@router.delete("/{key}")
def reset_setting(key: str, db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    """Remove the web value: the .env value applies again."""
    if key not in svc.EDITABLE:
        raise HTTPException(404, "Unknown setting")
    svc.reset(db, key)
    audit.record(db, principal, "setting reset", key)
    if key.startswith("docshield_"):
        get_engines().docshield.forget_probe()
    return svc.listing(db)


@router.post("/test-ocr")
def test_ocr():
    """Send a tiny real request to the text reader with the saved settings."""
    ocr = get_engines().ocr
    if ocr is None:
        raise HTTPException(404, "No text reader in this build")
    return ocr.probe()


@router.post("/test-docshield")
def test_docshield():
    """Send a tiny real request to the text and content check with the saved settings."""
    probe = get_engines().docshield.probe(force=True)
    return {"ok": probe["ok"], "error": probe["error"], "latency_ms": probe["latency_ms"]}


@router.post("/test-email")
def test_email(principal: Principal = Depends(require_key)):
    """Send a test message to the signed-in superadmin's address, with the saved settings."""
    to = principal.user.username if principal.user else ""
    if "@" not in to or not mail.enabled():
        return {"ok": False, "latency_ms": None,
                "error": "Save the mail server and the address of this server first, and sign in with an email address."}
    started = time.monotonic()
    try:
        mail.send(to, "ID Verify test email", "Email works.")
    except Exception as exc:
        return {"ok": False, "error": str(exc)[:300], "latency_ms": None}
    return {"ok": True, "error": None, "latency_ms": int((time.monotonic() - started) * 1000)}
