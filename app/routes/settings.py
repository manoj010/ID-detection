"""Settings you can change from the web UI (see app/services/app_settings.py)."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db import get_db
from app.engines import get_engines
from app.services import app_settings as svc

router = APIRouter(prefix="/v1/settings", tags=["settings"])


class SettingsIn(BaseModel):
    values: dict = Field(description="{setting name: new value}. A blank secret keeps the saved one.")
    updated_by: Optional[str] = None


@router.get("")
def get_settings_list(db: Session = Depends(get_db)):
    return svc.listing(db)


@router.put("")
def save_settings(body: SettingsIn, db: Session = Depends(get_db)):
    try:
        changed = svc.update(db, body.values, body.updated_by)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if any(k.startswith("docshield_") for k in changed):
        get_engines().docshield.forget_probe()
    return {"changed": changed, **svc.listing(db)}


@router.delete("/{key}")
def reset_setting(key: str, db: Session = Depends(get_db)):
    """Remove the web value: the .env value applies again."""
    if key not in svc.EDITABLE:
        raise HTTPException(404, "Unknown setting")
    svc.reset(db, key)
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
