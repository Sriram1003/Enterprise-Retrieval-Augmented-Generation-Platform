from __future__ import annotations

from contextlib import asynccontextmanager
import os

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from app.protection import ResourceError, log_failure
from app.request_guard import RequestGuard
from app.workers import pool
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from sqlalchemy import text

from app.config import get_settings
from app.database import SessionLocal, engine
from app.rate_limit import limiter
from app.routes import analytics_router, documents_router, search_router
from app.migrations import require_current_schema
from app.routes.workspaces import router as workspaces_router
from app.services.vector_service import get_qdrant_client
from app.durable import dispatcher
from app.storage_lock import StorageLock

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    app.state.ready = False
    settings.ensure_directories()
    with StorageLock():
        require_current_schema(engine)
        # Shared startup seeding is disabled: sample data needs explicit ownership.
        try:
            dispatcher.start()
            app.state.ready = True
            yield
        finally:
            app.state.ready = False
            dispatcher.stop()
            pool.close()


app = FastAPI(
    title="AI Semantic Search & RAG Platform",
    version="1.0.0",
    description="Production-ready retrieval-augmented generation platform with semantic search, hybrid retrieval, and grounded answer synthesis.",
    lifespan=lifespan,
)
app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)

@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    log_failure("internal_error", exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error", "request_id": getattr(request.state, "request_id", "internal")}
    )

@app.exception_handler(ResourceError)
async def resource_error(request: Request, exc: ResourceError):
    log_failure(exc.code, exc)
    return JSONResponse(status_code=exc.status,
        content={"detail": exc.message, "code": exc.code, "request_id": getattr(request.state, 'request_id', 'internal')},
        headers={"Retry-After": str(exc.retry)} if exc.retry else {})


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    return JSONResponse(status_code=422, content={"detail": "Invalid request fields or size limits. Check query, history and pagination.",
        "code": "validation_error", "request_id": getattr(request.state, 'request_id', 'internal')})


app.add_middleware(RequestGuard)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID", "Retry-After"],
)

app.include_router(documents_router)
app.include_router(search_router)
app.include_router(analytics_router)
app.include_router(workspaces_router)


@app.get("/live")
def liveness():
    return {"status": "alive"}


@app.get("/ready")
def readiness():
    if not getattr(app.state, "ready", False) or dispatcher.stop_event.is_set() or not dispatcher.thread or not dispatcher.thread.is_alive():
        return JSONResponse(status_code=503, content={"status": "degraded"})
    try:
        require_current_schema(engine)
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
        if settings.qdrant_url:
            get_qdrant_client().collection_exists("documents")
        elif not (settings.qdrant_path.is_dir() and os.access(settings.qdrant_path, os.R_OK | os.W_OK)):
            raise RuntimeError("Vector storage is unavailable")
    except Exception:
        return JSONResponse(status_code=503, content={"status": "degraded"})
    return {"status": "healthy"}


@app.get("/health")
def health_check():
    db_status = "ok"
    try:
        with SessionLocal() as db:
            db.execute(text("SELECT 1"))
    except Exception as exc:
        db_status = f"error: {type(exc).__name__}"

    qdrant_status = "ok"
    try:
        if settings.qdrant_url:
            exists = get_qdrant_client().collection_exists("documents")
            qdrant_status = "ok" if exists else "collection_missing"
        elif not (settings.qdrant_path.is_dir() and os.access(settings.qdrant_path, os.R_OK | os.W_OK)):
            qdrant_status = "unavailable"
    except Exception as exc:
        qdrant_status = f"error: {type(exc).__name__}"

    overall = "healthy" if db_status == "ok" and qdrant_status in {"ok", "collection_missing"} else "degraded"
    return {"status": overall}

# Triggering auto-reload

# Reloading after Exactness patch
