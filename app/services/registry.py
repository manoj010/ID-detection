"""Trained model versions in MySQL. At most one active per (stage, doc_slug)."""

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.engines.docuguard.pipeline import ModelRef
from app.models import TrainedModel


def active_model(db: Session, stage: str, slug: str | None) -> TrainedModel | None:
    q = select(TrainedModel).where(TrainedModel.stage == stage, TrainedModel.active.is_(True))
    q = q.where(TrainedModel.doc_slug.is_(None) if slug is None else TrainedModel.doc_slug == slug)
    return db.scalars(q.order_by(TrainedModel.created_at.desc())).first()


def lookup_for(db: Session):
    """A lookup function the pipeline can call without knowing about the database."""
    def lookup(stage: str, slug: str | None) -> ModelRef | None:
        m = active_model(db, stage, None if stage == "doc_type" else slug)
        return ModelRef(m.id, m.path, m.arch) if m else None
    return lookup


def _slot(stage: str, slug: str | None):
    cond = [TrainedModel.stage == stage]
    cond.append(TrainedModel.doc_slug.is_(None) if slug is None else TrainedModel.doc_slug == slug)
    return cond


def activate(db: Session, model: TrainedModel) -> None:
    db.execute(update(TrainedModel).where(*_slot(model.stage, model.doc_slug)).values(active=False))
    model.active = True
    db.commit()


def deactivate(db: Session, model: TrainedModel) -> None:
    model.active = False
    db.commit()
