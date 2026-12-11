import logging
import threading
from contextlib import asynccontextmanager

from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text

from app.auth import Principal, admin_only, require_key, staff_only
from app.config import ROOT, get_settings
from app.db import init_engine, session_factory
from app.engines import get_engines
from app.routes import audit as audit_routes, checks, customers, data, models, plans, profiles as profile_routes, rules, selfie as selfie_routes, settings as settings_routes, stats, training, users as user_routes
from app.services.checks import DOC_TYPES
from app.services import app_settings, audit, confidence, instructions, profiles, purge, users, worker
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
        users.seed_superadmin(db)
        app_settings.apply(db)
    if s.docuguard_enabled:
        found = get_engines().docuguard.status()["builtin_found"]
        if not found:
            log.warning(get_engines().docuguard.missing_models_message())
    worker.resume_unfinished()
    stop = threading.Event()
    purge.start_hourly(stop)
    yield
    stop.set()
    worker.shutdown()


app = FastAPI(title="ID Verify", version="0.1.0", lifespan=lifespan,
              description="Identity document checks: DocShield (vision LLM) + DocuGuard (ViT pipeline) + faces (InsightFace).")
@app.middleware("http")
async def safety_headers(request: Request, call_next):
    audit.address.set(request.client.host if request.client else None)  # for the activity log
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"  # another site cannot frame the buttons
    response.headers["Referrer-Policy"] = "same-origin"
    path = request.url.path
    if path.startswith("/v1/"):  # identity documents: never kept by a browser or proxy
        response.headers["Cache-Control"] = "no-store"
    elif path != "/docs":  # the UI is asked about each time, so an update shows without Ctrl+F5
        response.headers.setdefault("Cache-Control", "no-cache")
    return response


# checks and customers: any key or user (each sees only their own); profiles: signed-in people; the rest: admin only
for router in (checks.router, customers.router):
    app.include_router(router, dependencies=[Depends(require_key)])
for router in (profile_routes.router, stats.router):
    app.include_router(router, dependencies=[Depends(staff_only)])
for router in (plans.router, rules.router, settings_routes.router, data.router, training.router, models.router,
               user_routes.users_router, audit_routes.router):
    app.include_router(router, dependencies=[Depends(admin_only)])
app.include_router(user_routes.auth_router)  # sign-in itself needs no key
app.include_router(selfie_routes.router, dependencies=[Depends(require_key)])
app.include_router(selfie_routes.capture)  # the person with the link has no account: its token is checked


@app.get("/capture/{token}", include_in_schema=False)
def capture_page(token: str):
    return FileResponse(ROOT / "ui" / "capture.html")


def _caller(request: Request, x_api_key: str | None, session: str | None) -> Principal | None:
    with session_factory()() as db:
        try:
            return require_key(request, x_api_key, session, db)
        except HTTPException:
            return None


@app.get("/health", tags=["health"])
def health(request: Request, x_api_key: str | None = Header(default=None), idv_session: str | None = Cookie(default=None)):
    s = get_settings()
    db_ok = True
    try:
        with session_factory()() as db:
            db.execute(text("SELECT 1"))
    except Exception:
        db_ok = False
    engines = get_engines()
    builtin = engines.docuguard.status()
    docshield = engines.docshield.health()
    try:
        caller = _caller(request, x_api_key, idv_session)
    except Exception:  # no database
        caller = None
    if caller is None:  # error texts can name internal addresses
        docshield = {k: v for k, v in docshield.items() if k in ("configured", "working", "last_ok_at")}
    admin = caller is not None and caller.is_admin
    face = engines.face.status() if engines.face else {"loaded": False}
    if not admin:  # which models run here is the superadmin's business
        face = {"loaded": face.get("loaded"), "error": "Unavailable" if face.get("error") else None}
    return {
        "status": "ok" if db_ok else "degraded",
        "database": db_ok,
        "admin": admin,
        "docshield": {"enabled": s.docshield_enabled, "model": s.docshield_model if admin else "",
                      "reachable": engines.docshield.ping(), **docshield},
        "ocr": {"enabled": s.ocr_enabled, "model": s.ocr_model if admin else "", "configured": bool(engines.ocr and engines.ocr.configured)},
        "docuguard": {"enabled": s.docuguard_enabled, "builtin_models": len(builtin["builtin_found"]),
                      "device": builtin["device"]},
        "face": {"enabled": s.face_enabled, **face},
        "doc_types": DOC_TYPES,
        "auth_required": bool(s.api_key),
    }


def ui_page():
    return FileResponse(ROOT / "ui" / "index.html")


# Each page of the UI has its own address; app.js reads it and shows that page (so refresh and links work)
for name in ("check", "selfie", "selfie-review", "selfie-access", "project-access", "review", "customers", "rules", "profiles", "training", "models", "settings", "users", "account", "plans", "activity", "dashboard", "results", "reports", "register"):
    app.get(f"/{name}", include_in_schema=False)(ui_page)
for name in ("review", "selfie-review", "customers", "projects", "profiles"):  # one check, customer, or project page
    app.get(f"/{name}/{{rest:path}}", include_in_schema=False)(ui_page)


# The admin UI is the home page (http://host:8100). /ui/ still works for old links.
# Mounted last so the API routes, /docs and /health are matched first.
app.mount("/ui", StaticFiles(directory=ROOT / "ui", html=True), name="ui")
app.mount("/", StaticFiles(directory=ROOT / "ui", html=True), name="home")
