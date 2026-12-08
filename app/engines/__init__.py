"""Engine singletons. Tests replace them with set_engines()."""

from dataclasses import dataclass

from app.config import get_settings
from app.engines.docshield import DocShieldClient
from app.engines.docuguard.pipeline import DocuGuardEngine
from app.engines.face import FaceEngine


@dataclass
class Engines:
    docshield: DocShieldClient
    docuguard: DocuGuardEngine
    face: FaceEngine | None = None


_engines: Engines | None = None


def get_engines() -> Engines:
    global _engines
    if _engines is None:
        s = get_settings()
        _engines = Engines(DocShieldClient(s), DocuGuardEngine(s.builtin_models_dir), FaceEngine(s))
    return _engines


def set_engines(engines: Engines | None) -> None:
    global _engines
    _engines = engines
