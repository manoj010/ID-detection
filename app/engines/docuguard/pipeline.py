"""DocuGuard 3-stage pipeline (adapted from final-project/backend/routes/scan.py::run_pipeline).

Stage 1  document type      (trained doc-type model if active, else built-in ViT-Tiny)
Stage 2  real / fake        (trained model for the doc type if active, else built-in fallback) + TTA
Stage 3  fraud type         (only when stage 2 says fake)
"""

from __future__ import annotations

import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from PIL import Image

from app.engines.docuguard.model_loader import (
    BINARY_LABELS,
    DOC_TYPE_LABELS,
    FRAUD_TYPE_LABELS,
    get_device,
    load_binary_model,
    load_dit_binary_model,
    load_dit_fraud_type_model,
    load_fraud_type_model,
    load_resnet18_model,
    load_vit_model,
    predict_image,
    predict_with_tta,
    slugify_doc_type,
)

BUILTIN_FILES = {
    ("doc_type", None, "vit"): "vit_document_classifier_9k.pth",
    ("doc_type", None, "resnet18"): "resnet18_document_classifier_9k.pth",
    ("binary", "passport", "vit"): "vit_passport_binary_20k.pth",
    ("binary", "id_card", "vit"): "vit_id_card_binary_20k.pth",
    ("binary", "drivers_license", "vit"): "vit_drivers_license_binary_15k.pth",
    ("fraud_type", "passport", "vit"): "vit_passport_fraud_type_20k.pth",
    ("fraud_type", "id_card", "vit"): "vit_id_card_fraud_type_20k.pth",
    ("fraud_type", "drivers_license", "vit"): "vit_drivers_license_fraud_type_15k.pth",
    ("binary", "passport", "dit"): "dit_passport_binary_20k.pth",
    ("binary", "id_card", "dit"): "dit_id_card_binary_20k.pth",
    ("binary", "drivers_license", "dit"): "dit_drivers_license_binary_15k.pth",
    ("fraud_type", "passport", "dit"): "dit_passport_fraud_type_20k.pth",
    ("fraud_type", "id_card", "dit"): "dit_id_card_fraud_type_20k.pth",
    ("fraud_type", "drivers_license", "dit"): "dit_drivers_license_fraud_type_15k.pth",
}

# Built-in stage 1 labels -> doc slug
STAGE1_TO_SLUG = {"ID Card": "id_card", "Passport": "passport", "Driver License": "drivers_license"}
BUILTIN_SLUGS = {"passport", "id_card", "drivers_license"}


def builtin_slug_for(slug: str) -> str:
    """Which built-in forgery model judges a doc type that has no trained model."""
    if slug in BUILTIN_SLUGS:
        return slug
    if slug.startswith("drivers_license"):
        return "drivers_license"
    if slug.startswith("passport"):
        return "passport"
    return "id_card"


@dataclass
class ModelRef:
    """A trained model chosen from the registry."""
    id: str
    path: str
    arch: str


Lookup = Callable[[str, str | None], ModelRef | None]


class DocuGuardUnavailable(RuntimeError):
    pass


class DocuGuardEngine:
    def __init__(self, builtin_dir: Path, arch_preference: tuple[str, ...] = ("vit", "dit")):
        self.builtin_dir = Path(builtin_dir)
        self.arch_preference = arch_preference
        self.device = get_device()
        self._cache: dict[str, object] = {}
        self._lock = threading.Lock()

    # ── loading ──────────────────────────────────────────────────────────
    def clear_cache(self) -> None:
        with self._lock:
            self._cache.clear()

    def _load(self, stage: str, arch: str, path: str):
        with self._lock:
            if path in self._cache:
                return self._cache[path]
            if stage == "doc_type":
                model = load_resnet18_model(path, self.device) if arch == "resnet18" else load_vit_model(path, self.device)
            elif stage == "binary":
                model = load_dit_binary_model(path, self.device) if arch == "dit" else load_binary_model(path, self.device)
            else:
                model = load_dit_fraud_type_model(path, self.device) if arch == "dit" else load_fraud_type_model(path, self.device)
            self._cache[path] = model
            return model

    def builtin_path(self, stage: str, slug: str | None) -> tuple[str, str] | None:
        archs = ("vit", "resnet18") if stage == "doc_type" else self.arch_preference
        for arch in archs:
            name = BUILTIN_FILES.get((stage, slug, arch))
            if name and (self.builtin_dir / name).exists():
                return str(self.builtin_dir / name), arch
        return None

    def _resolve(self, stage: str, slug: str | None, lookup: Lookup):
        """(model, model_label) from an active trained model, else built-in, else (None, None)."""
        ref = lookup(stage, slug)
        if ref and Path(ref.path).exists():
            return self._load(stage, ref.arch, ref.path), f"trained:{ref.id}"
        builtin_slug = None if stage == "doc_type" else builtin_slug_for(slug or "id_card")
        found = self.builtin_path(stage, builtin_slug)
        if found:
            path, arch = found
            return self._load(stage, arch, path), f"builtin:{arch}:{builtin_slug or 'doc_type'}"
        return None, None

    def missing_models_message(self) -> str:
        """Say what is actually in the models folder, so a wrong copy is easy to spot."""
        d = self.builtin_dir
        if not d.exists():
            seen = "the folder does not exist"
        else:
            entries = sorted(p.name + ("/" if p.is_dir() else "") for p in d.iterdir() if p.name != "README.md")
            seen = "it contains: " + ", ".join(entries[:10]) if entries else "it is empty"
        return (
            f"No image check model files found in {d} ({seen}). Copy the 8 .pth files listed in "
            "models/README.md directly into the project's models/ folder (not a subfolder), then restart."
        )

    def status(self) -> dict:
        return {
            "builtin_dir": str(self.builtin_dir),
            "builtin_found": sorted(n for n in set(BUILTIN_FILES.values()) if (self.builtin_dir / n).exists()),
            "device": self.device,
        }

    # ── inference ────────────────────────────────────────────────────────
    def run(self, image: Image.Image, doc_type_hint: str | None, lookup: Lookup) -> dict:
        out: dict = {"doc_type": None, "binary": None, "fraud_type": None, "fallback": False}

        doc_model, doc_label = self._resolve("doc_type", None, lookup)
        if doc_model is not None:
            res = predict_image(doc_model, image, self.device, getattr(doc_model, "label_map", DOC_TYPE_LABELS))
            out["doc_type"] = {**res, "model": doc_label}

        if doc_type_hint:
            slug = slugify_doc_type(doc_type_hint)
        elif out["doc_type"]:
            predicted = out["doc_type"]["predicted"]
            slug = STAGE1_TO_SLUG.get(predicted) or slugify_doc_type(predicted)
        else:
            slug = "id_card"
        out["judged_as"] = slug

        bin_model, bin_label = self._resolve("binary", slug, lookup)
        if bin_model is None:
            raise DocuGuardUnavailable(self.missing_models_message())
        out["fallback"] = bin_label.startswith("builtin:") and slug not in BUILTIN_SLUGS
        res = predict_with_tta(bin_model, image, self.device, getattr(bin_model, "label_map", BINARY_LABELS))
        out["binary"] = {**res, "model": bin_label}
        is_fake = str(res["predicted"]).lower() == "fake"
        out["verdict"] = "fake" if is_fake else "real"

        if is_fake:
            ft_model, ft_label = self._resolve("fraud_type", slug, lookup)
            if ft_model is not None:
                res = predict_with_tta(ft_model, image, self.device, getattr(ft_model, "label_map", FRAUD_TYPE_LABELS))
                out["fraud_type"] = {**res, "model": ft_label}
        return out
