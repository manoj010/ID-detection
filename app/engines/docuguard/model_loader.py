"""
Copied from final-project/backend/utils/model_loader.py (DocuGuard).
The JSON model registry was removed: active trained models live in MySQL (app/services/registry.py).

Model loader for document analysis inference.
Supports document type classification (ViT-Tiny, ResNet18),
binary forgery detection (ViT-Small, DiT-Base), and fraud type classification (ViT-Small, DiT-Base),
including dynamic class counts and label maps from custom-trained checkpoints.
"""

import re
import torch
import torch.nn as nn
import torch.nn.functional as F
import numpy as np
from PIL import Image
import timm
import albumentations as A
from albumentations.pytorch import ToTensorV2
from torchvision.models import resnet18


# ── Label Maps ────────────────────────────────────────────────────────────────

DOC_TYPE_LABELS = {0: "ID Card", 1: "Passport", 2: "Driver License"}
BINARY_LABELS = {0: "Real", 1: "Fake"}
FRAUD_TYPE_LABELS = {0: "face_morphing", 1: "face_replacement"}

# Keep old name for backward compat
LABEL_MAP = DOC_TYPE_LABELS


def slugify_doc_type(name: str) -> str:
    """Normalize a document type label (e.g. 'Nepali Citizenship') into a filesystem-safe slug."""
    known = {
        "id card": "id_card",
        "passport": "passport",
        "driver license": "drivers_license",
        "drivers license": "drivers_license",
        "driving license": "drivers_license",
    }
    key = re.sub(r"\s+", " ", (name or "").strip().lower())
    if key in known:
        return known[key]
    slug = re.sub(r"[^a-z0-9]+", "_", key).strip("_")
    return slug or "custom_doc"


# ── Model Architectures ──────────────────────────────────────────────────────

class ViTTinyClassifier(nn.Module):
    """ViT-Tiny (timm-backed) for document type classification (3 classes).
    Checkpoint keys: vit.cls_token, vit.pos_embed, vit.blocks.<i>.*, vit.norm.*, head.1.*"""
    def __init__(self, num_classes=3, dropout=0.2):
        super().__init__()
        self.vit = timm.create_model("vit_tiny_patch16_224", pretrained=False, num_classes=0)
        self.head = nn.Sequential(
            nn.Dropout(dropout),
            nn.Linear(self.vit.embed_dim, num_classes),
        )

    def forward(self, x):
        return self.head(self.vit(x))


class ResNet18Classifier(nn.Module):
    """ResNet-18 head for document-type classification. Checkpoint stores the
    backbone under `resnet.*` and the head as Sequential(Dropout, Linear(feat_dim, num_classes))."""
    def __init__(self, num_classes=3, dropout=0.3):
        super().__init__()
        self.resnet = resnet18(weights=None)
        feat_dim = self.resnet.fc.in_features
        self.resnet.fc = nn.Sequential(
            nn.Dropout(dropout),
            nn.Linear(feat_dim, num_classes),
        )

    def forward(self, x):
        return self.resnet(x)


class ViTBinaryClassifier(nn.Module):
    """ViT-Small for binary forgery detection (Real vs Fake)."""
    def __init__(self, model_name="vit_small_patch16_224", num_classes=2, dropout=0.1):
        super().__init__()
        self.vit = timm.create_model(model_name, pretrained=False, num_classes=0)
        num_features = self.vit.embed_dim
        self.classifier = nn.Sequential(
            nn.LayerNorm(num_features),
            nn.Linear(num_features, num_features // 2),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(num_features // 2, num_classes),
        )

    def forward(self, x):
        return self.classifier(self.vit(x))


class ViTFraudTypeClassifier(nn.Module):
    """ViT-Small for fraud type classification (Morphing vs Replacement)."""
    def __init__(self, model_name="vit_small_patch16_224", num_classes=2, dropout=0.1):
        super().__init__()
        self.vit = timm.create_model(model_name, pretrained=False, num_classes=0)
        num_features = self.vit.embed_dim
        self.classifier = nn.Sequential(
            nn.LayerNorm(num_features),
            nn.Linear(num_features, num_features // 2),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(num_features // 2, num_classes),
        )

    def forward(self, x):
        return self.classifier(self.vit(x))


class DiTBinaryClassifier(nn.Module):
    """DiT-Base (microsoft/dit-base) for binary forgery detection (Real vs Fake).
    Uses vit_base_patch16_224 backbone with layer scale to match DiT/BEiT architecture."""
    def __init__(self, num_classes=2, dropout=0.1):
        super().__init__()
        self.backbone = timm.create_model(
            "vit_base_patch16_224", pretrained=False, num_classes=0, init_values=1e-5
        )
        num_features = 768
        self.classifier = nn.Sequential(
            nn.LayerNorm(num_features),
            nn.Linear(num_features, num_features // 2),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(num_features // 2, num_classes),
        )

    def forward(self, x):
        return self.classifier(self.backbone(x))


class DiTFraudTypeClassifier(nn.Module):
    """DiT-Base for fraud type classification (Morphing vs Replacement)."""
    def __init__(self, num_classes=2, dropout=0.1):
        super().__init__()
        self.backbone = timm.create_model(
            "vit_base_patch16_224", pretrained=False, num_classes=0, init_values=1e-5
        )
        num_features = 768
        self.classifier = nn.Sequential(
            nn.LayerNorm(num_features),
            nn.Linear(num_features, num_features // 2),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(num_features // 2, num_classes),
        )

    def forward(self, x):
        return self.classifier(self.backbone(x))


# ── State Dict Loading ───────────────────────────────────────────────────────

def _extract_state_and_meta(checkpoint, default_label_map: dict, weight_key: str):
    label_map = default_label_map
    if isinstance(checkpoint, dict):
        if "label_map" in checkpoint and isinstance(checkpoint["label_map"], dict):
            label_map = {int(k): v for k, v in checkpoint["label_map"].items()}
        key = next((k for k in ("model_state_dict", "state_dict") if k in checkpoint), None)
        state = checkpoint[key] if key else checkpoint
    else:
        state = checkpoint

    num_classes = len(label_map)
    if isinstance(state, dict) and weight_key in state and hasattr(state[weight_key], "shape"):
        num_classes = int(state[weight_key].shape[0])
        if len(label_map) != num_classes:
            label_map = {i: label_map.get(i, f"Class {i}") for i in range(num_classes)}

    return state, label_map, num_classes


def _load_state(model, checkpoint):
    if isinstance(checkpoint, dict):
        key = next((k for k in ("model_state_dict", "state_dict") if k in checkpoint), None)
        state = checkpoint[key] if key else checkpoint
    else:
        state = checkpoint
    missing, unexpected = model.load_state_dict(state, strict=False)
    if missing or unexpected:
        import warnings
        warnings.warn(
            f"State-dict mismatch loading {type(model).__name__}: "
            f"{len(missing)} missing, {len(unexpected)} unexpected. "
            f"missing[:3]={list(missing)[:3]}  unexpected[:3]={list(unexpected)[:3]}",
            RuntimeWarning,
        )
    return model


# ── Model Loaders ────────────────────────────────────────────────────────────

def load_vit_model(path: str, device="cpu"):
    ckpt = torch.load(path, map_location=device, weights_only=False)
    _, label_map, num_classes = _extract_state_and_meta(ckpt, DOC_TYPE_LABELS, "head.1.weight")
    model = ViTTinyClassifier(num_classes=num_classes)
    _load_state(model, ckpt)
    model.label_map = label_map
    return model.to(device).eval()


def load_resnet18_model(path: str, device="cpu"):
    ckpt = torch.load(path, map_location=device, weights_only=False)
    _, label_map, num_classes = _extract_state_and_meta(ckpt, DOC_TYPE_LABELS, "resnet.fc.1.weight")
    model = ResNet18Classifier(num_classes=num_classes)
    _load_state(model, ckpt)
    model.label_map = label_map
    return model.to(device).eval()


def load_binary_model(path: str, device="cpu"):
    ckpt = torch.load(path, map_location=device, weights_only=False)
    _, label_map, num_classes = _extract_state_and_meta(ckpt, BINARY_LABELS, "classifier.4.weight")
    model = ViTBinaryClassifier(num_classes=num_classes)
    _load_state(model, ckpt)
    model.label_map = label_map
    return model.to(device).eval()


def load_fraud_type_model(path: str, device="cpu"):
    ckpt = torch.load(path, map_location=device, weights_only=False)
    _, label_map, num_classes = _extract_state_and_meta(ckpt, FRAUD_TYPE_LABELS, "classifier.4.weight")
    model = ViTFraudTypeClassifier(num_classes=num_classes)
    _load_state(model, ckpt)
    model.label_map = label_map
    return model.to(device).eval()


def load_dit_binary_model(path: str, device="cpu"):
    ckpt = torch.load(path, map_location=device, weights_only=False)
    _, label_map, num_classes = _extract_state_and_meta(ckpt, BINARY_LABELS, "classifier.4.weight")
    model = DiTBinaryClassifier(num_classes=num_classes)
    _load_state(model, ckpt)
    model.label_map = label_map
    return model.to(device).eval()


def load_dit_fraud_type_model(path: str, device="cpu"):
    ckpt = torch.load(path, map_location=device, weights_only=False)
    _, label_map, num_classes = _extract_state_and_meta(ckpt, FRAUD_TYPE_LABELS, "classifier.4.weight")
    model = DiTFraudTypeClassifier(num_classes=num_classes)
    _load_state(model, ckpt)
    model.label_map = label_map
    return model.to(device).eval()


# ── Transforms ───────────────────────────────────────────────────────────────

def get_transforms():
    return A.Compose([
        A.Resize(224, 224),
        A.Normalize(mean=(0.485, 0.456, 0.406), std=(0.229, 0.224, 0.225)),
        ToTensorV2(),
    ])


def get_tta_transforms():
    """Test-Time Augmentation: 4 views (base, scale down, scale up, brightness)."""
    base = A.Compose([
        A.Resize(224, 224),
        A.Normalize(mean=(0.485, 0.456, 0.406), std=(0.229, 0.224, 0.225)),
        ToTensorV2(),
    ])
    scale_down = A.Compose([
        A.Resize(224, 224),
        A.Affine(scale=(0.95, 0.95), p=1.0),
        A.Normalize(mean=(0.485, 0.456, 0.406), std=(0.229, 0.224, 0.225)),
        ToTensorV2(),
    ])
    scale_up = A.Compose([
        A.Resize(224, 224),
        A.Affine(scale=(1.05, 1.05), p=1.0),
        A.Normalize(mean=(0.485, 0.456, 0.406), std=(0.229, 0.224, 0.225)),
        ToTensorV2(),
    ])
    brightness = A.Compose([
        A.Resize(224, 224),
        A.ColorJitter(brightness=0.1, contrast=0, saturation=0, hue=0, p=1.0),
        A.Normalize(mean=(0.485, 0.456, 0.406), std=(0.229, 0.224, 0.225)),
        ToTensorV2(),
    ])
    return [base, scale_down, scale_up, brightness]


# ── Prediction Functions ─────────────────────────────────────────────────────

def predict_image(model, image: Image.Image, device="cpu", label_map=None) -> dict:
    """Standard single-view prediction."""
    if label_map is None:
        label_map = DOC_TYPE_LABELS

    img_np = np.array(image.convert("RGB"))
    transform = get_transforms()
    tensor = transform(image=img_np)["image"].unsqueeze(0).to(device)

    with torch.no_grad():
        outputs = model(tensor)
        probs = F.softmax(outputs, dim=1)
        idx = probs.argmax(dim=1).item()
        confidence = probs[0][idx].item()

    return {
        "predicted": label_map[idx],
        "confidence": round(confidence, 4),
        "probabilities": {
            label_map[i]: round(probs[0][i].item(), 4)
            for i in range(len(label_map))
        },
    }


def predict_with_tta(model, image: Image.Image, device="cpu", label_map=None) -> dict:
    """Predict with Test-Time Augmentation (4 views averaged)."""
    if label_map is None:
        label_map = BINARY_LABELS

    img_np = np.array(image.convert("RGB"))
    tta_transforms = get_tta_transforms()
    all_probs = []

    with torch.no_grad():
        for t in tta_transforms:
            tensor = t(image=img_np)["image"].unsqueeze(0).to(device)
            outputs = model(tensor)
            probs = F.softmax(outputs, dim=1)
            all_probs.append(probs.cpu())

    avg_probs = torch.stack(all_probs).mean(dim=0)
    idx = avg_probs.argmax(dim=1).item()
    confidence = avg_probs[0][idx].item()

    return {
        "predicted": label_map[idx],
        "confidence": round(confidence, 4),
        "probabilities": {
            label_map[i]: round(avg_probs[0][i].item(), 4)
            for i in range(len(label_map))
        },
    }


# Keep old predict() for backward compat
def predict(model, image: Image.Image, device="cpu") -> dict:
    return predict_image(model, image, device=device, label_map=DOC_TYPE_LABELS)


def get_device() -> str:
    if torch.cuda.is_available():
        return "cuda"
    if hasattr(torch.backends, "mps") and torch.backends.mps.is_available():
        return "mps"
    return "cpu"
