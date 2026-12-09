import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.auth import admin_only, require_key
from app.config import ROOT, get_settings
from app.db import init_engine, session_factory
from app.engines import get_engines
from app.routes import checks, customers, data, models, profiles as profile_routes, rules, settings as settings_routes, training
from app.services.checks import DOC_TYPES
from app.services import app_settings, confidence, instructions, profiles, worker
from app.services.training import fail_interrupted_runs

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("id-verify")


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    if not s.api_key:
        log.warning("API_KEY is empty: every /v1 route is open. Fine on 127.0.0.1, not on a network.")
    init_engine()
    for d in (s.uploads_dir, s.samples_dir, s.trained_models_dir, s.faces_dir):
        d.mkdir(parents=True, exist_ok=True)
    with session_factory()() as db:
        fail_interrupted_runs(db)
        instructions.seed_defaults(db)
        confidence.seed_defaults(db)
        profiles.seed_defaults(db)
        app_settings.apply(db)
    if s.docuguard_enabled:
        found = get_engines().docuguard.status()["builtin_found"]
        if not found:
            log.warning(get_engines().docuguard.missing_models_message())
    worker.resume_unfinished()
    yield
    worker.shutdown()


app = FastAPI(title="ID Verify", version="0.1.0", lifespan=lifespan,
              description="Identity document checks: DocShield (vision LLM) + DocuGuard (ViT pipeline) + faces (InsightFace).")
# checks and customers: any key (a profile's key only sees its own profile); everything else: admin only
for router in (checks.router, customers.router):
    app.include_router(router, dependencies=[Depends(require_key)])
for router in (profile_routes.router, rules.router, settings_routes.router, data.router, training.router, models.router):
    app.include_router(router, dependencies=[Depends(admin_only)])
@app.get("/health", tags=["health"])
def health():
    s = get_settings()
    db_ok = True
    try:
        with session_factory()() as db:
            db.execute(text("SELECT 1"))
    except Exception:
        db_ok = False
    engines = get_engines()
    builtin = engines.docuguard.status()
    return {
        "status": "ok" if db_ok else "degraded",
        "database": db_ok,
        "docshield": {"enabled": s.docshield_enabled, "model": s.docshield_model,
                      "reachable": engines.docshield.ping(), **engines.docshield.health()},
        "ocr": {"enabled": s.ocr_enabled, "model": s.ocr_model, "configured": bool(engines.ocr and engines.ocr.configured)},
        "docuguard": {"enabled": s.docuguard_enabled, "builtin_models": len(builtin["builtin_found"]),
                      "device": builtin["device"]},
        "face": {"enabled": s.face_enabled, **(engines.face.status() if engines.face else {"loaded": False})},
        "doc_types": DOC_TYPES,
        "auth_required": bool(s.api_key),
    }


# The admin UI is the home page (http://host:8100). /ui/ still works for old links.
# Mounted last so the API routes, /docs and /health are matched first.
app.mount("/ui", StaticFiles(directory=ROOT / "ui", html=True), name="ui")
app.mount("/", StaticFiles(directory=ROOT / "ui", html=True), name="home")
