"""Anti-spoofing: is this a face in front of the camera, or a photo or screen showing one?

Two small MiniFASNet models from minivision-ai/Silent-Face-Anti-Spoofing (Apache 2.0) look at the
face and its surroundings at two zoom levels. Their files are taken from BUILTIN_MODELS_DIR if there,
else downloaded once (3.7 MB, checksum verified) into STORAGE_DIR/liveness.
"""

from __future__ import annotations

import hashlib
import logging
import threading
from pathlib import Path

import numpy as np
from PIL import Image

log = logging.getLogger(__name__)

SOURCE = ("https://raw.githubusercontent.com/minivision-ai/Silent-Face-Anti-Spoofing/"
          "b6d5f04ad78778917853b25c778acef6d5626d15/resources/anti_spoof_models/")
# file -> (model, how much of the surroundings its crop takes in, sha256)
MODELS = {
    "2.7_80x80_MiniFASNetV2.pth": ("MiniFASNetV2", 2.7, "a5eb02e1843f19b5386b953cc4c9f011c3f985d0ee2bb9819eea9a142099bec0"),
    "4_0_0_80x80_MiniFASNetV1SE.pth": ("MiniFASNetV1SE", 4.0, "84ee1d37d96894d5e82de5a57df044ef80a58be2b218b5ed7cdfd875ec2f5990"),
}


class LivenessUnavailable(RuntimeError):
    pass


def crop_box(width: int, height: int, bbox, scale: float) -> tuple[int, int, int, int]:
    """The face box grown `scale` times and kept inside the picture (as the models were trained)."""
    x1, y1, x2, y2 = bbox
    w, h = max(1.0, x2 - x1), max(1.0, y2 - y1)
    scale = min((height - 1) / h, (width - 1) / w, scale)
    nw, nh = w * scale, h * scale
    left = min(max(0.0, x1 + w / 2 - nw / 2), width - 1 - nw)
    top = min(max(0.0, y1 + h / 2 - nh / 2), height - 1 - nh)
    return int(left), int(top), int(left + nw) + 1, int(top + nh) + 1


class LivenessEngine:
    def __init__(self, settings):
        self.settings = settings
        self._models = None
        self._error: str | None = None
        self._lock = threading.Lock()

    def _file(self, name: str, sha: str) -> Path:
        local = self.settings.builtin_models_dir / name
        path = local if local.exists() else self.settings.storage_dir / "liveness" / name
        if not path.exists():
            import httpx

            res = httpx.get(SOURCE + name, timeout=60, follow_redirects=True)
            res.raise_for_status()
            path.parent.mkdir(parents=True, exist_ok=True)
            part = path.with_suffix(".part")
            part.write_bytes(res.content)
            part.replace(path)
        if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
            raise LivenessUnavailable(f"{path} is not the expected model file (checksum differs). Delete it.")
        return path

    def _load(self):
        if self._models is not None:
            return self._models
        with self._lock:
            if self._models is None:
                try:
                    import torch

                    from app.engines import minifasnet

                    models = []
                    for name, (kind, scale, sha) in MODELS.items():
                        net = getattr(minifasnet, kind)(conv6_kernel=(5, 5))
                        state = torch.load(self._file(name, sha), map_location="cpu", weights_only=True)
                        net.load_state_dict({k.removeprefix("module."): v for k, v in state.items()})
                        models.append((net.eval(), scale))
                except Exception as exc:
                    self._error = f"Could not load the anti-spoofing models: {exc}"
                    raise LivenessUnavailable(self._error) from exc
                self._models, self._error = models, None
        return self._models

    def score(self, image: Image.Image, bbox) -> float:
        """0..1: how much the two models think the face in `bbox` is a live one."""
        import cv2
        import torch

        models = self._load()
        bgr = np.asarray(image.convert("RGB"))[:, :, ::-1]
        total = 0.0
        for net, scale in models:
            x1, y1, x2, y2 = crop_box(image.width, image.height, bbox, scale)
            patch = cv2.resize(np.ascontiguousarray(bgr[y1:y2, x1:x2]), (80, 80))
            x = torch.from_numpy(patch.transpose(2, 0, 1).copy()).float().unsqueeze(0)  # BGR, 0..255
            with torch.no_grad():
                total += float(torch.softmax(net(x), dim=1)[0, 1])  # class 1 = live
        return total / len(models)

    def status(self) -> dict:
        return {"loaded": self._models is not None, "error": self._error}
