from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from sqlalchemy import text
import traceback

from app.config import get_settings
from app.database import Base, SessionLocal, engine
from app.rate_limit import limiter
from app.routes import analytics_router, documents_router, search_router
from app.services.seed_service import seed_sample_documents
from app.services.vector_service import get_qdrant_client

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.ensure_directories()
    Base.metadata.create_all(bind=engine)
    seed_sample_documents()
    yield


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
    return JSONResponse(
        status_code=500,
        content={"detail": str(exc), "traceback": traceback.format_exc()}
    )

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(documents_router)
app.include_router(search_router)
app.include_router(analytics_router)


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
        client = get_qdrant_client()
        exists = client.collection_exists("documents")
        qdrant_status = "ok" if exists else "collection_missing"
    except Exception as exc:
        qdrant_status = f"error: {type(exc).__name__}"

    overall = "healthy" if db_status == "ok" and qdrant_status in {"ok", "collection_missing"} else "degraded"
    return {
        "status": overall,
        "components": {
            "database": db_status,
            "qdrant": qdrant_status,
            "llm": {
                "provider": settings.llm_provider,
                "model": settings.llm_model,
            },
        },
    }

# Triggering auto-reload

# Reloading after Exactness patch
