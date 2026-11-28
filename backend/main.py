"""FastAPI entry point:  uvicorn backend.main:app --reload

Serves the JSON API and, at "/", the MeetFlow web app (static files in web/).
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.staticfiles import StaticFiles

from backend.api import actions, audio, auth, meetings, projects, roadmaps, system, transcripts
from backend.core.config import ROOT_DIR, get_settings
from backend.core.errors import install_error_handlers
from backend.core.security import require_api_key
from backend.version import APP_NAME, VERSION
from database.connection import init_db, session_scope


def _startup() -> None:
    settings = get_settings()
    logging.basicConfig(level=settings.app.log_level, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    for sub in ("uploads", "audio", "transcripts", "exports"):
        (settings.storage_path / sub).mkdir(parents=True, exist_ok=True)
    init_db()
    from backend.services.pipeline_service import recover_interrupted_jobs

    n = recover_interrupted_jobs()
    if n:
        logging.getLogger(__name__).warning("Marked %d interrupted job(s) as failed; retry them from the UI", n)
    with session_scope() as db:
        projects.system_project(db)
        system.apply_retention(db)


@asynccontextmanager
async def lifespan(_: FastAPI):
    _startup()
    yield


app = FastAPI(
    title=f"{APP_NAME} API",
    version=VERSION,
    description="Local-first meeting-to-execution API: transcription, diarization, minutes, action items, roadmaps.",
    lifespan=lifespan,
)
install_error_handlers(app)

# The web app only loads its own files; nothing is fetched from third-party servers.
CSP = ("default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
       "media-src 'self' blob:; connect-src 'self'; font-src 'self' data:; frame-ancestors 'none'; base-uri 'self'; "
       "form-action 'self'")


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "same-origin")
    if not request.url.path.startswith(("/docs", "/redoc")):  # Swagger UI loads its own CDN assets
        response.headers.setdefault("Content-Security-Policy", CSP)
    return response


secured = [Depends(require_api_key)]
app.include_router(system.public_router)
app.include_router(auth.router)
for r in (system.router, projects.router, meetings.router, transcripts.router, actions.router, roadmaps.router,
          audio.router):
    app.include_router(r, dependencies=secured)

# Web UI last, so API routes always win. Hash-based routing means one index.html serves every page.
WEB_DIR = ROOT_DIR / "web"
if WEB_DIR.is_dir():
    app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")
