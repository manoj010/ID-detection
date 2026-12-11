"""Face detection and embeddings with InsightFace (SCRFD detector + ArcFace).

The model pack loads on first use; if it is not on disk yet InsightFace downloads it
(~280 MB for buffalo_l) into FACE_MODELS_DIR. Loading is shared and thread-safe.
"""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass

import numpy as np
from PIL import Image

log = logging.getLogger(__name__)


class FaceUnavailable(RuntimeError):
    pass


@dataclass
class DetectedFace:
    bbox: tuple[float, float, float, float]  # x1, y1, x2, y2 in image pixels
    score: float
    embedding: np.ndarray  # 512 float32, L2-normalised
    kps: np.ndarray | None = None  # eyes (as seen in the picture, left then right), nose, mouth corners

    @property
    def width(self) -> float:
        return self.bbox[2] - self.bbox[0]

    @property
    def area(self) -> float:
        return self.width * (self.bbox[3] - self.bbox[1])


def similarity(a: np.ndarray, b: np.ndarray) -> float:
    """Cosine similarity of two normalised embeddings, -1..1."""
    return float(np.dot(a, b))


class FaceEngine:
    def __init__(self, settings):
        self.settings = settings
        self._app = None
        self._error: str | None = None
        self._lock = threading.Lock()

    def _load(self):
        if self._app is not None:
            return self._app
        with self._lock:
            if self._app is None:
                try:
                    from insightface.app import FaceAnalysis
                except ImportError as exc:
                    self._error = "insightface is not installed (pip install insightface onnxruntime)"
                    raise FaceUnavailable(self._error) from exc
                s = self.settings
                root = s.insightface_dir
                root.mkdir(parents=True, exist_ok=True)
                try:
                    app = FaceAnalysis(name=s.face_model, root=str(root),
                                       allowed_modules=["detection", "recognition"])
                    app.prepare(ctx_id=0, det_thresh=s.face_det_thresh,
                                det_size=(s.face_det_size, s.face_det_size))
                except Exception as exc:
                    self._error = f"Could not load InsightFace model '{s.face_model}' from {root}: {exc}"
                    raise FaceUnavailable(self._error) from exc
                self._app, self._error = app, None
                log.info("InsightFace %s loaded from %s", s.face_model, root)
        return self._app

    def detect(self, image: Image.Image) -> list[DetectedFace]:
        """Every face in the image, largest first."""
        app = self._load()
        bgr = np.asarray(image.convert("RGB"))[:, :, ::-1].copy()
        faces = []
        for f in app.get(bgr):
            emb = f.normed_embedding
            if emb is None:
                continue
            x1, y1, x2, y2 = (float(v) for v in f.bbox)
            faces.append(DetectedFace((x1, y1, x2, y2), float(f.det_score), emb.astype(np.float32), f.kps))
        faces.sort(key=lambda f: f.area, reverse=True)
        return faces

    def status(self) -> dict:
        return {"loaded": self._app is not None, "model": self.settings.face_model,
                "models_dir": str(self.settings.insightface_dir), "error": self._error}
