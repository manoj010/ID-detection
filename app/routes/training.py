from typing import Literal, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.auth import require_admin
from app.db import get_db
from app.models import TrainingRun, TrainingSample
from app.routes.checks import read_upload
from app.services import training
from app.services.checks import iso, normalize_doc_type, normalize_fraud_type

router = APIRouter(prefix="/v1/training", tags=["training"], dependencies=[Depends(require_admin)])


def sample_out(s: TrainingSample) -> dict:
    return {
        "id": s.id, "doc_type": s.doc_slug, "label": s.label, "fraud_type": s.fraud_type,
        "source": s.source, "check_id": s.check_id, "width": s.width, "height": s.height,
        "image_url": f"/v1/training/samples/{s.id}/image", "created_by": s.created_by, "created_at": iso(s.created_at),
    }


def run_out(r: TrainingRun) -> dict:
    return {
        "id": r.id, "status": r.status, "stage": r.stage, "doc_type": r.doc_type, "arch": r.arch,
        "epochs": r.epochs, "batch_size": r.batch_size, "learning_rate": r.learning_rate, "device": r.device,
        "tasks_total": r.tasks_total, "tasks_completed": r.tasks_completed, "progress": r.progress,
        "current_task": r.current_task, "history": r.history or [], "error": r.error,
        "started_by": r.started_by, "started_at": iso(r.started_at), "finished_at": iso(r.finished_at),
    }


@router.get("/samples")
def list_samples(
    doc_type: Optional[str] = None,
    label: Optional[Literal["real", "fake"]] = None,
    source: Optional[Literal["review", "admin"]] = None,
    limit: int = Query(60, ge=1, le=500),
    db: Session = Depends(get_db),
):
    q = select(TrainingSample)
    if doc_type:
        q = q.where(TrainingSample.doc_slug == normalize_doc_type(doc_type))
    if label:
        q = q.where(TrainingSample.label == label)
    if source:
        q = q.where(TrainingSample.source == source)
    rows = db.scalars(q.order_by(TrainingSample.created_at.desc()).limit(limit)).all()
    return {"summary": training.dataset_summary(db), "items": [sample_out(s) for s in rows]}


@router.post("/samples", status_code=201)
def upload_samples(
    files: list[UploadFile] = File(...),
    doc_type: str = Form(...),
    label: Literal["real", "fake"] = Form(...),
    fraud_type: Optional[str] = Form(None),
    uploaded_by: Optional[str] = Form(None),
    db: Session = Depends(get_db),
):
    slug = normalize_doc_type(doc_type)
    if not slug:
        raise HTTPException(422, "doc_type is required")
    added, errors = [], []
    for f in files:
        try:
            stored, _ = storage.save(read_upload(f), "samples")
        except (storage.InvalidImage, HTTPException) as exc:
            errors.append({"filename": f.filename, "error": getattr(exc, "detail", None) or str(exc)})
            continue
        s = TrainingSample(
            doc_type=slug, doc_slug=slug, label=label,
            fraud_type=normalize_fraud_type(fraud_type) if label == "fake" else None,
            image_path=stored.rel_path, image_sha256=stored.sha256, width=stored.width, height=stored.height,
            source="admin", created_by=(uploaded_by or "admin").strip() or "admin",
        )
        db.add(s)
        added.append(s)
    db.commit()
    if not added and errors:
        raise HTTPException(422, errors[0]["error"])
    return {"added": [sample_out(s) for s in added], "errors": errors, "summary": training.dataset_summary(db)}


@router.get("/samples/{sample_id}/image")
def sample_image(sample_id: str, db: Session = Depends(get_db)):
    s = db.get(TrainingSample, sample_id)
    if not s or not storage.absolute(s.image_path).exists():
        raise HTTPException(404, "Sample not found")
    return FileResponse(storage.absolute(s.image_path))


@router.delete("/samples/{sample_id}")
def delete_sample(sample_id: str, db: Session = Depends(get_db)):
    s = db.get(TrainingSample, sample_id)
    if not s:
        raise HTTPException(404, "Sample not found")
    path = s.image_path
    db.delete(s)
    db.commit()
    # the file may be shared by another sample with the same content
    if not db.scalar(select(TrainingSample.id).where(TrainingSample.image_path == path)):
        storage.absolute(path).unlink(missing_ok=True)
    return {"deleted": True, "summary": training.dataset_summary(db)}


class RunIn(BaseModel):
    stage: Literal["doc_type", "binary", "fraud_type", "all"] = "all"
    doc_type: Optional[str] = None
    arch: Literal["vit", "resnet18"] = "vit"
    epochs: int = Field(5, ge=1, le=50)
    batch_size: int = Field(8, ge=1, le=64)
    learning_rate: float = Field(1e-4, gt=0, le=0.1)
    started_by: Optional[str] = Field(None, max_length=191)


@router.post("/runs", status_code=202)
def start_run(body: RunIn, db: Session = Depends(get_db)):
    try:
        run = training.start_run(
            db, stage=body.stage, doc_type=normalize_doc_type(body.doc_type), arch=body.arch, epochs=body.epochs,
            batch_size=body.batch_size, learning_rate=body.learning_rate, by=body.started_by or "admin",
        )
    except training.TrainingBusy as exc:
        raise HTTPException(409, str(exc))
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return run_out(run)


@router.get("/runs")
def list_runs(limit: int = Query(20, ge=1, le=100), db: Session = Depends(get_db)):
    rows = db.scalars(select(TrainingRun).order_by(TrainingRun.started_at.desc()).limit(limit)).all()
    return {"items": [run_out(r) for r in rows]}


@router.get("/runs/{run_id}")
def get_run(run_id: str, db: Session = Depends(get_db)):
    r = db.get(TrainingRun, run_id)
    if not r:
        raise HTTPException(404, "Run not found")
    db.refresh(r)
    return run_out(r)
