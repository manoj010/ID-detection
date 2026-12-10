import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.auth import admin_only, require_key, staff_only
from app.config import ROOT, get_settings
from app.db import init_engine, session_factory
from app.engines import get_engines
from app.routes import checks, customers, data, models, plans, profiles as profile_routes, rules, settings as settings_routes, stats, templates, training, users as user_routes
from app.services.checks import DOC_TYPES
from app.services import app_settings, confidence, instructions, profiles, users, worker
from app.services.training import fail_interrupted_runs

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("id-verify")


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    if not s.api_key and not s.login_required:
        log.warning("API_KEY is empty: every /v1 route is open. Fine on 127.0.0.1, not on a network.")
    init_engine()
    for d in (s.uploads_dir, s.samples_dir, s.trained_models_dir, s.faces_dir):
        d.mkdir(parents=True, exist_ok=True)
    with session_factory()() as db:
        fail_interrupted_runs(db)
        instructions.seed_defaults(db)
        confidence.seed_defaults(db)
        profiles.seed_defaults(db)
        profiles.seed_templates(db)
        users.seed_superadmin(db)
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
# checks and customers: any key or user (each sees only their own); profiles: signed-in people; the rest: admin only
for router in (checks.router, customers.router):
    app.include_router(router, dependencies=[Depends(require_key)])
for router in (profile_routes.router, stats.router):
    app.include_router(router, dependencies=[Depends(staff_only)])
for router in (plans.router, templates.router, rules.router, settings_routes.router, data.router, training.router, models.router,
               user_routes.users_router):
    app.include_router(router, dependencies=[Depends(admin_only)])
app.include_router(user_routes.auth_router)  # sign-in itself needs no key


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


def ui_page():
    return FileResponse(ROOT / "ui" / "index.html")


# Each page of the UI has its own address; app.js reads it and shows that page (so refresh and links work)
for name in ("check", "review", "customers", "rules", "profiles", "templates", "training", "models", "settings", "users", "account", "plans", "dashboard", "results", "reports"):
    app.get(f"/{name}", include_in_schema=False)(ui_page)
for name in ("review", "customers"):  # one check, one customer
    app.get(f"/{name}/{{rest:path}}", include_in_schema=False)(ui_page)


# The admin UI is the home page (http://host:8100). /ui/ still works for old links.
# Mounted last so the API routes, /docs and /health are matched first.
app.mount("/ui", StaticFiles(directory=ROOT / "ui", html=True), name="ui")
app.mount("/", StaticFiles(directory=ROOT / "ui", html=True), name="home")
