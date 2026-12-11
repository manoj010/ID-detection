import io
import os
import tempfile
from pathlib import Path

import pytest

_TMP = Path(tempfile.mkdtemp(prefix="idverify-test-"))
os.environ.update({
    "DATABASE_URL": "sqlite://",
    "STORAGE_DIR": str(_TMP / "storage"),
    "BUILTIN_MODELS_DIR": str(_TMP / "no-models"),
    "DOCSHIELD_BASE_URL": "http://docshield.test",
    "LOGIN_REQUIRED": "false",  # test_users.py switches it on
    "LIMITS_ENABLED": "true",  # off by default in the app; the tests check that limits still work when on
})

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

from app import db as db_module  # noqa: E402
from app.config import get_settings  # noqa: E402
from app.engines import Engines, set_engines  # noqa: E402

CLIENT = ADMIN = {}  # no API keys for now


class FakeDocShield:
    configured = True

    def __init__(self):
        self.result = {"verdict": "real", "confidence": 90, "summary": "ok", "real_indicators": ["clean"],
                       "fake_indicators": [], "regions": [], "fields": {"full_name_en": "Ram Sharma"}}
        self.error = None

    def ping(self):
        return True

    def forget_probe(self):
        pass

    def probe(self, force=False):
        return {"ok": True, "error": None, "at": None, "latency_ms": 1}

    def health(self):
        return {"configured": True, "working": True, "probe": {"ok": True, "error": None, "at": None, "latency_ms": 1},
                "last_ok_at": None, "last_error": None, "last_error_at": None}

    classification = None  # what classify() answers; None = no answer (the type stays as sent)
    classify_calls = 0

    def classify(self, content, mime, img):
        self.classify_calls += 1
        if isinstance(self.classification, Exception):
            raise self.classification
        return self.classification

    def analyze(self, content, mime, img, doc_type=None, instructions=None):
        self.doc_type = doc_type
        self.instructions = instructions
        if self.error:
            raise RuntimeError(self.error)
        return dict(self.result)


class FakeDocuGuard:
    def __init__(self):
        self.verdict = "real"
        self.calls = []

    def run(self, image, hint, lookup):
        self.calls.append((hint, lookup("binary", hint)))
        slug = hint or "id_card"
        return {"doc_type": {"predicted": "ID Card", "confidence": 0.9, "model": "builtin:vit"},
                "judged_as": slug, "fallback": slug == "citizenship",
                "binary": {"predicted": self.verdict.title(), "confidence": 0.8, "model": "builtin:vit:id_card"},
                "fraud_type": None, "verdict": self.verdict}

    def clear_cache(self):
        pass

    def status(self):
        return {"builtin_dir": "x", "builtin_found": [], "device": "cpu"}

    def missing_models_message(self) -> str:
        return "No DocuGuard model files found in x (test fake)."


class FakeOcr:
    """The text reader. By default it reads the same fields as the fake DocShield."""
    configured = True

    def __init__(self):
        self.fields = {"full_name_en": "Ram Sharma"}
        self.error = None
        self.calls = 0

    def read(self, content, mime, img, doc_type=None):
        self.calls += 1
        if self.error:
            raise RuntimeError(self.error)
        from app.engines.docshield import normalize_fields
        return {"fields": normalize_fields(self.fields), "model": "fake-reader", "seen_size": [1, 1]}

    def probe(self):
        return {"ok": True, "error": None, "latency_ms": 1}


def fake_face(bbox=(10, 2, 50, 38), score=0.9, seed=1):
    import numpy as np
    from app.engines.face import DetectedFace
    v = np.random.default_rng(seed).standard_normal(512).astype(np.float32)
    return DetectedFace(bbox, score, v / np.linalg.norm(v))


class FakeFace:
    """By default each distinct image shows a different person (the same image, the same
    person); set .faces to control it."""

    def __init__(self):
        self.faces = None
        self.error = None

    def detect(self, image):
        if self.error:
            raise RuntimeError(self.error)
        if self.faces is None:
            import hashlib
            return [fake_face(seed=int(hashlib.sha256(image.tobytes()).hexdigest()[:8], 16))]
        return sorted(self.faces, key=lambda f: f.area, reverse=True)

    def status(self):
        return {"loaded": True, "model": "fake", "models_dir": "x", "error": None}


@pytest.fixture
def engines():
    e = Engines(FakeDocShield(), FakeDocuGuard(), FakeFace(), FakeOcr())
    set_engines(e)
    yield e
    set_engines(None)


@pytest.fixture
def client(engines):
    get_settings.cache_clear()
    db_module._engine = None
    db_module._SessionLocal = None
    from app.main import app
    with TestClient(app) as c:
        yield c
    # let background training threads finish before their tables are dropped
    import threading
    for t in threading.enumerate():
        if t.name.startswith("train-"):
            t.join(timeout=30)
    db_module.Base.metadata.drop_all(db_module._engine)


def png(color=(200, 30, 30), size=(64, 40)) -> bytes:
    """A distinct image per colour: random noise seeded by the colour, so perceptual hashes differ."""
    import random
    rnd = random.Random(hash(color))
    img = Image.new("RGB", size, color)
    img.putdata([tuple(rnd.randrange(256) for _ in range(3)) for _ in range(size[0] * size[1])])
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def upload_check(client, color=(200, 30, 30), **form):
    return client.post("/v1/checks", headers=CLIENT, files={"image": ("id.png", png(color), "image/png")}, data=form)
