from __future__ import annotations

import logging
import uuid
from contextlib import asynccontextmanager

from fastapi import APIRouter, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import text

from app.config import get_settings
from app.db import get_sessionmaker
from app.errors import install_error_handlers
from app.routers import analyses, arrangements, assets, auth, ensembles, instruments, jobs, projects
from app.seed import seed_instruments

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
log = logging.getLogger("app")


@asynccontextmanager
async def lifespan(app: FastAPI):
    s = get_settings()
    if s.seed_instruments_on_startup:
        with get_sessionmaker()() as db:
            n = seed_instruments(db)
            if n:
                log.info("seeded %d instrument profiles", n)
    log.info("API started env=%s pipeline=%s", s.app_env, s.pipeline_profile)
    yield


def create_app() -> FastAPI:
    s = get_settings()
    app = FastAPI(
        title="AI Orchestrator API",
        version="0.1.0",
        openapi_url="/api/v1/openapi.json",
        docs_url="/api/v1/docs" if s.app_env != "production" else None,
        redoc_url=None,
        lifespan=lifespan,
    )
    install_error_handlers(app)
    if s.app_env != "production":
        app.add_middleware(
            CORSMiddleware,
            allow_origins=s.cors_origins,
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    @app.middleware("http")
    async def request_context(request: Request, call_next):
        rid = request.headers.get("x-request-id") or str(uuid.uuid4())
        request.state.request_id = rid[:64]
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.request_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Frame-Options"] = "DENY"
        return response

    api = APIRouter(prefix="/api/v1")

    @api.get("/health", tags=["health"])
    def health() -> dict:
        status = {"status": "ok", "env": s.app_env, "pipeline_profile": s.pipeline_profile,
                  "analysis_profile": s.analysis_profile, "db": "ok", "queue": "ok"}  # fmt: skip
        try:
            with get_sessionmaker()() as db:
                db.execute(text("select 1"))
        except Exception:
            status["db"] = "error"
            status["status"] = "degraded"
        if not s.celery_eager:
            try:
                import redis

                redis.Redis.from_url(s.redis_url, socket_connect_timeout=1).ping()
            except Exception:
                status["queue"] = "error"
                status["status"] = "degraded"
        return status

    for r in (auth, projects, assets, instruments, ensembles, arrangements, analyses, jobs):
        api.include_router(r.router)
    app.include_router(api)
    return app


app = create_app()
