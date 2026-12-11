from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.auth import Principal, require_key
from app.db import get_db
from app.engines import get_engines
from app.models import TrainedModel
from app.services import audit, registry
from app.services.checks import iso

router = APIRouter(prefix="/v1/models", tags=["models"])


def model_out(m: TrainedModel) -> dict:
    return {
        "id": m.id, "stage": m.stage, "doc_type": m.doc_slug, "arch": m.arch, "file": m.path.replace("\\", "/").rsplit("/", 1)[-1],
        "label_map": m.label_map, "val_acc": m.val_acc, "num_samples": m.num_samples,
        "run_id": m.run_id, "active": m.active, "activation_note": m.activation_note,
        "created_at": iso(m.created_at),
    }


@router.get("")
def list_models(db: Session = Depends(get_db)):
    rows = db.scalars(select(TrainedModel).order_by(TrainedModel.created_at.desc())).all()
    return {"builtin": get_engines().docuguard.status(), "trained": [model_out(m) for m in rows]}


def _get(db: Session, model_id: str) -> TrainedModel:
    m = db.get(TrainedModel, model_id)
    if not m:
        raise HTTPException(404, "Model not found")
    return m


@router.post("/{model_id}/activate")
def activate(model_id: str, db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    m = _get(db, model_id)
    m.activation_note = "Activated by an admin."
    registry.activate(db, m)
    get_engines().docuguard.clear_cache()
    audit.record(db, principal, "model activated", m.doc_slug or m.stage)
    return model_out(m)


@router.post("/{model_id}/deactivate")
def deactivate(model_id: str, db: Session = Depends(get_db), principal: Principal = Depends(require_key)):
    m = _get(db, model_id)
    m.activation_note = "Deactivated by an admin."
    registry.deactivate(db, m)
    get_engines().docuguard.clear_cache()
    audit.record(db, principal, "model deactivated", m.doc_slug or m.stage)
    return model_out(m)
