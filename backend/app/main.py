from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
import traceback

from app.config import get_settings
from app.database import Base, engine
from app.routes import analytics_router, documents_router, search_router

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings.ensure_directories()
    Base.metadata.create_all(bind=engine)
    yield


app = FastAPI(
    title="AI Semantic Search & RAG Platform",
    version="1.0.0",
    description="Production-ready retrieval-augmented generation platform with semantic search, hybrid retrieval, and grounded answer synthesis.",
    lifespan=lifespan,
)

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
    return {"status": "healthy"}

# Triggering auto-reload

# Reloading after Exactness patch
