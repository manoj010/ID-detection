"""Dataset rules and the background trainer.

The PyTorch parts (losses, transforms, warm-start, training loop) are copied from
final-project/backend/utils/trainer.py. What changed: samples come from MySQL,
progress is written to `training_runs`, and every finished model is stored as a
new version in `trained_models` and made active.
"""

from __future__ import annotations

import copy
import logging
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Optional

import albumentations as A
import numpy as np
import timm
import torch
import torch.nn as nn
import torch.nn.functional as F
from albumentations.pytorch import ToTensorV2
from PIL import Image, ImageOps
from sklearn.model_selection import train_test_split
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import storage
from app.config import get_settings
from app.db import session_factory
from app.engines import get_engines
from app.engines.docuguard.model_loader import (
    BINARY_LABELS,
    ResNet18Classifier,
    ViTBinaryClassifier,
    ViTFraudTypeClassifier,
    ViTTinyClassifier,
    get_device,
)
from app.engines.docuguard.pipeline import BUILTIN_FILES, builtin_slug_for
from app.models import TrainedModel, TrainingRun, TrainingSample, new_id, utcnow
from app.services import registry

log = logging.getLogger(__name__)

STAGES = ("doc_type", "binary", "fraud_type", "all")
_RUN_LOCK = threading.Lock()


class TrainingBusy(RuntimeError):
    pass


# ── Dataset summary / readiness ─────────────────────────────────────────────

def dataset_summary(db: Session) -> dict:
    rows = db.scalars(select(TrainingSample)).all()
    by_doc: dict[str, dict] = {}
    for s in rows:
        e = by_doc.setdefault(s.doc_slug, {
            "doc_type": s.doc_slug, "total": 0, "real": 0, "fake": 0,
            "from_review": 0, "from_admin": 0, "fraud_types": {},
        })
        e["total"] += 1
        e[s.label] += 1
        e["from_review" if s.source == "review" else "from_admin"] += 1
        if s.label == "fake" and s.fraud_type:
            e["fraud_types"][s.fraud_type] = e["fraud_types"].get(s.fraud_type, 0) + 1
    for e in by_doc.values():
        e["binary_ready"] = e["real"] >= 2 and e["fake"] >= 2
        e["fraud_type_ready"] = len([c for c in e["fraud_types"].values() if c >= 2]) >= 2
    return {
        "total_samples": len(rows),
        "doc_type_ready": len([e for e in by_doc.values() if e["total"] >= 2]) >= 2,
        "doc_types": sorted(by_doc.values(), key=lambda e: e["doc_type"]),
    }


# ── Loss & datasets (from final-project) ────────────────────────────────────

class FocalLoss(nn.Module):
    def __init__(self, alpha: float = 1.0, gamma: float = 2.0):
        super().__init__()
        self.alpha, self.gamma = alpha, gamma

    def forward(self, inputs, targets):
        ce = F.cross_entropy(inputs, targets, reduction="none")
        pt = torch.exp(-ce)
        return (self.alpha * (1 - pt) ** self.gamma * ce).mean()


class ImageClassificationDataset(torch.utils.data.Dataset):
    def __init__(self, samples: list[tuple[Path, int]], transform):
        self.samples, self.transform = samples, transform

    def __len__(self) -> int:
        return len(self.samples)

    def __getitem__(self, idx: int):
        path, label = self.samples[idx]
        img = np.array(ImageOps.exif_transpose(Image.open(path)).convert("RGB"))
        return self.transform(image=img)["image"], torch.tensor(label, dtype=torch.long)


_NORM = A.Normalize(mean=(0.485, 0.456, 0.406), std=(0.229, 0.224, 0.225))


def _transforms(stage: str):
    if stage == "doc_type":
        train = A.Compose([
            A.Resize(224, 224),
            A.Affine(scale=(0.92, 1.08), translate_percent=(-0.05, 0.05), rotate=(-10, 10), p=0.6),
            A.ColorJitter(brightness=0.15, contrast=0.15, saturation=0.1, hue=0.02, p=0.5),
            _NORM, ToTensorV2(),
        ])
    else:  # lighter transforms keep subtle tampering artefacts
        train = A.Compose([
            A.Resize(224, 224),
            A.Affine(scale=(0.95, 1.05), translate_percent=(-0.03, 0.03), rotate=(-5, 5), p=0.5),
            A.ColorJitter(brightness=0.08, contrast=0.08, saturation=0.05, hue=0, p=0.4),
            _NORM, ToTensorV2(),
        ])
    return train, A.Compose([A.Resize(224, 224), _NORM, ToTensorV2()])


# ── Warm start from built-in or currently active weights ────────────────────

def _load_matching_weights(model: nn.Module, ckpt_path: Path, skip_prefixes: tuple[str, ...]) -> bool:
    if not ckpt_path.exists():
        return False
    try:
        ckpt = torch.load(str(ckpt_path), map_location="cpu", weights_only=False)
        if isinstance(ckpt, dict):
            key = next((k for k in ("model_state_dict", "state_dict") if k in ckpt), None)
            state = ckpt[key] if key else ckpt
        else:
            state = ckpt
        own = model.state_dict()
        keep = {k: v for k, v in state.items()
                if not any(k.startswith(p) for p in skip_prefixes) and k in own and own[k].shape == v.shape}
        if keep:
            model.load_state_dict(keep, strict=False)
            return True
    except Exception as exc:
        log.warning("Could not warm-start from %s: %s", ckpt_path, exc)
    return False


def _build_model(stage: str, arch: str, num_classes: int, warm_from: list[Path]) -> nn.Module:
    if stage == "doc_type":
        model = ResNet18Classifier(num_classes) if arch == "resnet18" else ViTTinyClassifier(num_classes)
        skip = ("resnet.fc.",) if arch == "resnet18" else ("head.",)
    else:
        model = ViTBinaryClassifier(num_classes=num_classes) if stage == "binary" else ViTFraudTypeClassifier(num_classes=num_classes)
        # real/fake keeps the whole head (same classes); fraud types may differ, so re-learn the class layer
        skip = () if stage == "binary" else ("classifier.4.",)
    if any(_load_matching_weights(model, p, skip) for p in warm_from):
        return model
    try:  # no local weights: fall back to ImageNet weights (needs internet once)
        if stage == "doc_type" and arch != "resnet18":
            model.vit = timm.create_model("vit_tiny_patch16_224", pretrained=True, num_classes=0)
        elif stage != "doc_type":
            model.vit = timm.create_model("vit_small_patch16_224", pretrained=True, num_classes=0)
    except Exception as exc:
        log.warning("Training from scratch, no pretrained weights: %s", exc)
    return model


def _split(samples: list[tuple[Path, int]]):
    if len(samples) < 4:
        return samples, samples
    labels = [lbl for _, lbl in samples]
    counts = {lbl: labels.count(lbl) for lbl in set(labels)}
    val_size = max(len(counts), round(len(samples) * 0.2))
    if len(samples) - val_size < len(counts):
        return samples, samples
    stratify = labels if all(c >= 2 for c in counts.values()) else None
    try:
        return tuple(train_test_split(samples, test_size=val_size, random_state=42, stratify=stratify))
    except ValueError:
        return samples, samples


def train_single_model(*, task: dict, epochs: int, batch_size: int, learning_rate: float,
                       save_path: Path, progress_cb: Callable[[dict], None]) -> dict:
    device = get_device()
    stage, samples, label_map = task["stage"], task["samples"], task["label_map"]
    train_s, val_s = _split(samples)
    train_tf, val_tf = _transforms(stage)
    criterion = nn.CrossEntropyLoss() if stage == "doc_type" else FocalLoss(gamma=2.0)

    train_dl = torch.utils.data.DataLoader(ImageClassificationDataset(train_s, train_tf),
                                           batch_size=max(1, min(batch_size, len(train_s))), shuffle=True)
    val_dl = torch.utils.data.DataLoader(ImageClassificationDataset(val_s, val_tf),
                                         batch_size=max(1, min(batch_size, len(val_s))))

    model = _build_model(stage, task["arch"], len(label_map), task["warm_from"]).to(device)
    optimizer = torch.optim.AdamW(model.parameters(), lr=learning_rate, weight_decay=0.01)
    best_acc, best_state = -1.0, copy.deepcopy(model.state_dict())

    for epoch in range(1, epochs + 1):
        model.train()
        loss_sum = correct = total = 0
        for x, y in train_dl:
            x, y = x.to(device), y.to(device)
            optimizer.zero_grad()
            logits = model(x)
            loss = criterion(logits, y)
            loss.backward()
            optimizer.step()
            loss_sum += float(loss.item()) * x.size(0)
            correct += int((logits.argmax(1) == y).sum())
            total += x.size(0)

        model.eval()
        v_loss = v_correct = v_total = 0
        with torch.no_grad():
            for x, y in val_dl:
                x, y = x.to(device), y.to(device)
                logits = model(x)
                v_loss += float(criterion(logits, y).item()) * x.size(0)
                v_correct += int((logits.argmax(1) == y).sum())
                v_total += x.size(0)
        val_acc = v_correct / max(1, v_total)
        if val_acc >= best_acc:
            best_acc, best_state = val_acc, copy.deepcopy(model.state_dict())
        progress_cb({
            "task": task["name"], "epoch": epoch, "epochs": epochs,
            "train_loss": round(loss_sum / max(1, total), 4), "train_acc": round(correct / max(1, total), 4),
            "val_loss": round(v_loss / max(1, v_total), 4), "val_acc": round(val_acc, 4),
        })

    save_path.parent.mkdir(parents=True, exist_ok=True)
    torch.save({
        "model_state_dict": best_state, "label_map": label_map, "arch": task["arch"], "stage": stage,
        "doc_slug": task.get("doc_slug"), "val_acc": round(best_acc, 4), "num_samples": len(samples),
        "trained_at": datetime.now(timezone.utc).isoformat(),
    }, str(save_path))
    return {"val_acc": round(best_acc, 4), "num_samples": len(samples)}


# Tests replace this to avoid real training.
trainer_fn: Callable[..., dict] = train_single_model


# ── Tasks from the samples in MySQL ─────────────────────────────────────────

def _warm_paths(db: Session, stage: str, slug: str | None, arch: str) -> list[Path]:
    paths = []
    active = registry.active_model(db, stage, slug)
    if active:
        paths.append(Path(active.path))
    builtin_dir = get_settings().builtin_models_dir
    key_slug = None if stage == "doc_type" else builtin_slug_for(slug or "id_card")
    name = BUILTIN_FILES.get((stage, key_slug, "vit" if stage != "doc_type" else arch))
    if name:
        paths.append(builtin_dir / name)
    return paths


def build_tasks(db: Session, stage: str, doc_type: Optional[str], arch: str) -> list[dict]:
    items = [s for s in db.scalars(select(TrainingSample)).all() if storage.absolute(s.image_path).exists()]
    if not items:
        raise ValueError("No training samples yet.")
    target = doc_type
    tasks: list[dict] = []

    if stage in ("doc_type", "all"):
        by_doc: dict[str, list[TrainingSample]] = {}
        for s in items:
            by_doc.setdefault(s.doc_slug, []).append(s)
        classes = sorted(d for d, rows in by_doc.items() if len(rows) >= 2)
        if len(classes) >= 2:
            idx = {name: i for i, name in enumerate(classes)}
            tasks.append({
                "name": "Stage 1 · document type", "stage": "doc_type", "arch": arch, "doc_slug": None,
                "label_map": {i: n for n, i in idx.items()},
                "samples": [(storage.absolute(s.image_path), idx[s.doc_slug]) for s in items if s.doc_slug in idx],
                "warm_from": _warm_paths(db, "doc_type", None, arch),
            })
        elif stage == "doc_type":
            raise ValueError("Document type training needs at least 2 document types with at least 2 images each.")

    groups: dict[str, list[TrainingSample]] = {}
    for s in items:
        if not target or s.doc_slug == target:
            groups.setdefault(s.doc_slug, []).append(s)

    if stage in ("binary", "all"):
        for slug, rows in sorted(groups.items()):
            reals = [s for s in rows if s.label == "real"]
            fakes = [s for s in rows if s.label == "fake"]
            if len(reals) >= 2 and len(fakes) >= 2:
                tasks.append({
                    "name": f"Stage 2 · {slug} real vs fake", "stage": "binary", "arch": "vit", "doc_slug": slug,
                    "label_map": dict(BINARY_LABELS),
                    "samples": [(storage.absolute(s.image_path), 0) for s in reals]
                    + [(storage.absolute(s.image_path), 1) for s in fakes],
                    "warm_from": _warm_paths(db, "binary", slug, "vit"),
                })
        if stage == "binary" and not tasks:
            raise ValueError("Real/fake training needs at least 2 real and 2 fake images for a document type.")

    if stage in ("fraud_type", "all"):
        for slug, rows in sorted(groups.items()):
            fakes = [s for s in rows if s.label == "fake" and s.fraud_type]
            counts: dict[str, int] = {}
            for s in fakes:
                counts[s.fraud_type] = counts.get(s.fraud_type, 0) + 1
            kinds = sorted(k for k, c in counts.items() if c >= 2)
            if len(kinds) >= 2:
                idx = {k: i for i, k in enumerate(kinds)}
                tasks.append({
                    "name": f"Stage 3 · {slug} fraud type", "stage": "fraud_type", "arch": "vit", "doc_slug": slug,
                    "label_map": {i: k for k, i in idx.items()},
                    "samples": [(storage.absolute(s.image_path), idx[s.fraud_type]) for s in fakes if s.fraud_type in idx],
                    "warm_from": _warm_paths(db, "fraud_type", slug, "vit"),
                })
        if stage == "fraud_type" and not any(t["stage"] == "fraud_type" for t in tasks):
            raise ValueError("Fraud type training needs at least 2 fraud types with at least 2 fake images each.")

    if not tasks:
        raise ValueError("Not enough labelled samples yet: at least 2 real and 2 fake for one document type, "
                         "or 2 document types with 2 images each.")
    return tasks


# ── Runs ────────────────────────────────────────────────────────────────────

def activation_decision(db: Session, model: TrainedModel) -> tuple[bool, str]:
    """Go live only with enough data, a decent score, and a better score than the active version."""
    s = get_settings()
    acc = f"{model.val_acc:.0%}"
    if model.num_samples < s.min_activate_samples:
        return False, f"Kept inactive: {model.num_samples} samples, needs {s.min_activate_samples} to go live on its own."
    if model.val_acc < s.min_activate_val_acc:
        return False, f"Kept inactive: validation accuracy {acc} is below {s.min_activate_val_acc:.0%}."
    current = registry.active_model(db, model.stage, model.doc_slug)
    if current and current.id != model.id and model.val_acc <= current.val_acc:
        return False, f"Kept inactive: {acc} does not beat the active version ({current.val_acc:.0%})."
    return True, f"Activated: validation accuracy {acc} on {model.num_samples} samples."


def fail_interrupted_runs(db: Session) -> None:
    for run in db.scalars(select(TrainingRun).where(TrainingRun.status == "running")).all():
        run.status, run.error, run.finished_at = "failed", "Interrupted by a server restart.", utcnow()
    db.commit()


def start_run(db: Session, *, stage: str, doc_type: Optional[str], arch: str, epochs: int,
              batch_size: int, learning_rate: float, by: str, background: bool = True) -> TrainingRun:
    if stage not in STAGES:
        raise ValueError(f"stage must be one of {', '.join(STAGES)}")
    if not _RUN_LOCK.acquire(blocking=False):
        raise TrainingBusy("A training run is already in progress.")
    try:
        tasks = build_tasks(db, stage, doc_type, arch)
        run = TrainingRun(
            id=new_id(), status="running", stage=stage, doc_type=doc_type, arch=arch, epochs=epochs,
            batch_size=batch_size, learning_rate=learning_rate, device=get_device(),
            tasks_total=len(tasks), current_task=tasks[0]["name"], history=[], started_by=by,
        )
        db.add(run)
        db.commit()
    except Exception:
        _RUN_LOCK.release()
        raise

    args = (run.id, tasks, epochs, batch_size, learning_rate)
    if background:
        threading.Thread(target=_execute, args=args, daemon=True, name=f"train-{run.id}").start()
    else:
        _execute(*args)
        db.refresh(run)
    return run


def _execute(run_id: str, tasks: list[dict], epochs: int, batch_size: int, learning_rate: float) -> None:
    db = session_factory()()
    try:
        run = db.get(TrainingRun, run_id)
        total_steps = max(1, len(tasks) * epochs)
        done = 0
        for i, task in enumerate(tasks):
            run.current_task = task["name"]
            db.commit()

            def on_epoch(stats: dict):
                nonlocal done
                done += 1
                run.history = [*(run.history or []), stats]
                run.progress = min(99, round(done / total_steps * 100))
                db.commit()

            model_id = new_id()
            slot = task["doc_slug"] or "doc_type"
            save_path = get_settings().trained_models_dir / f"{task['stage']}_{slot}_{model_id[:8]}.pth"
            res = trainer_fn(task=task, epochs=epochs, batch_size=batch_size, learning_rate=learning_rate,
                             save_path=save_path, progress_cb=on_epoch)

            model = TrainedModel(
                id=model_id, stage=task["stage"], doc_slug=task["doc_slug"], doc_type=task["doc_slug"],
                arch=task["arch"], path=str(save_path.resolve()),
                label_map={str(k): v for k, v in task["label_map"].items()},
                val_acc=res["val_acc"], num_samples=res["num_samples"], run_id=run_id,
            )
            db.add(model)
            db.flush()
            go_live, model.activation_note = activation_decision(db, model)
            if go_live:
                registry.activate(db, model)
                get_engines().docuguard.clear_cache()
            run.history = [*(run.history or []), {
                "task": task["name"], "model_id": model.id, "activated": go_live, "note": model.activation_note,
            }]
            run.tasks_completed = i + 1
            db.commit()

        run.status, run.progress, run.finished_at = "completed", 100, utcnow()
        db.commit()
    except Exception as exc:
        log.exception("Training run %s failed", run_id)
        db.rollback()
        run = db.get(TrainingRun, run_id)
        if run:
            run.status, run.error, run.finished_at = "failed", str(exc), utcnow()
            db.commit()
    finally:
        db.close()
        _RUN_LOCK.release()
