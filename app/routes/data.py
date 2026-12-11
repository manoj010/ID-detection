"""Delete all data (Settings > Danger zone)."""

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.auth import Principal, require_key
from app.db import get_db
from app.engines import get_engines
from app.services import audit, data_reset

router = APIRouter(prefix="/v1/data", tags=["data"])


class ResetIn(BaseModel):
    confirm: str
    include_config: bool = False


@router.get("/summary")
def data_summary(db: Session = Depends(get_db)):
    """How much would be deleted."""
    return data_reset.summary(db)


@router.post("/reset")
def reset_all(body: ResetIn, db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    """Delete every check, customer, training sample, run and trained model, and their files.
    `confirm` must be exactly "DELETE ALL DATA". include_config also resets rules, bars and settings."""
    if body.confirm != data_reset.CONFIRM:
        raise HTTPException(422, f'To confirm, send "{data_reset.CONFIRM}" exactly.')
    try:
        result = data_reset.reset(db, body.include_config)
    except data_reset.ResetBlocked as exc:
        raise HTTPException(409, str(exc)) from exc
    get_engines().docuguard.clear_cache()
    audit.record(db, principal, "all data deleted", detail={"config_reset": body.include_config})
    return result
