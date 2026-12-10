"""Start over: delete the data the app collected, keep the app itself.

Deleted: checks (and so customers), training samples, training runs, trained models, and the files they
point to (uploads, face crops, training images, trained model files). Kept: the built-in DocuGuard models,
the InsightFace models, .env and, unless asked, your rules, confidence bars and settings.
"""

from __future__ import annotations

import logging
import shutil
from pathlib import Path

from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import ApiRequest, Check, ConfidenceRule, Profile, ProfileAccess, ProfileKey, Rule, Setting, Template, TrainedModel, TrainingRun, TrainingSample

log = logging.getLogger(__name__)

CONFIRM = "DELETE ALL DATA"


class ResetBlocked(RuntimeError):
    pass


def _dirs() -> dict[str, Path]:
    s = get_settings()
    return {"uploads": s.uploads_dir, "face_crops": s.faces_dir, "training_images": s.samples_dir, "trained_models": s.trained_models_dir}


def _files(path: Path) -> tuple[int, int]:
    if not path.exists():
        return 0, 0
    files = [p for p in path.rglob("*") if p.is_file()]
    return len(files), sum(p.stat().st_size for p in files)


def summary(db: Session) -> dict:
    n = lambda model: db.scalar(select(func.count()).select_from(model)) or 0  # noqa: E731
    files = {name: _files(p) for name, p in _dirs().items()}
    return {
        "checks": n(Check), "customers": db.scalar(select(func.count(func.distinct(Check.external_ref)))) or 0,
        "training_samples": n(TrainingSample), "training_runs": n(TrainingRun), "trained_models": n(TrainedModel),
        "own_rules": db.scalar(select(func.count()).select_from(Rule).where(Rule.builtin_key.is_(None))) or 0,
        "files": sum(c for c, _ in files.values()), "bytes": sum(b for _, b in files.values()),
    }


def _empty(path: Path) -> int:
    """Remove everything inside `path` (not `path` itself). Only folders directly inside the storage folder."""
    root = get_settings().storage_dir.resolve()
    path = path.resolve()
    if path.parent != root:
        raise RuntimeError(f"Refusing to empty {path}: not a folder directly inside the storage folder")
    removed = 0
    if path.exists():
        for child in path.iterdir():
            removed += _files(child)[0] if child.is_dir() else 1
            shutil.rmtree(child) if child.is_dir() else child.unlink()
    path.mkdir(parents=True, exist_ok=True)
    return removed


def reset(db: Session, include_config: bool = False) -> dict:
    if db.scalar(select(func.count()).select_from(Check).where(Check.status == "processing")):
        raise ResetBlocked("Some checks are still being processed. Wait for them to finish, then try again.")
    if db.scalar(select(func.count()).select_from(TrainingRun).where(TrainingRun.status == "running")):
        raise ResetBlocked("A training run is in progress. Wait for it to finish, then try again.")

    before = summary(db)
    # children before parents
    for model in (TrainingSample, TrainedModel, TrainingRun, Check, ApiRequest):
        db.execute(delete(model))
    if include_config:
        for model in (Rule, ConfidenceRule, Setting, ProfileAccess, ProfileKey, Template):
            db.execute(delete(model))
        db.execute(delete(Profile).where(Profile.is_default.is_(False)))
        db.execute(update(Profile).values(overrides={}))
    db.commit()
    removed_files = sum(_empty(p) for p in _dirs().values())

    if include_config:
        from app.services import app_settings, confidence, instructions, profiles

        instructions.seed_defaults(db)
        confidence.seed_defaults(db)
        profiles.seed_templates(db)
        app_settings.apply(db)
    log.warning("All data deleted (%s)", before)
    return {"deleted": before, "files_removed": removed_files, "config_reset": include_config}
