from __future__ import annotations

import importlib
from typing import TYPE_CHECKING

# Lazy imports — heavy dependencies (sentence-transformers, faiss)
# are only loaded when the service is actually used, not at import time.

if TYPE_CHECKING:
    from app.services.chunking_service import ChunkingService
    from app.services.document_service import DocumentService, IngestionResult
    from app.services.embedding_service import EmbeddingService
    from app.services.ocr_service import ExtractionError, OCRService
    from app.services.vector_service import VectorService


def __getattr__(name: str):
    module_map = {
        "ChunkingService": "app.services.chunking_service",
        "DocumentService": "app.services.document_service",
        "IngestionResult": "app.services.document_service",
        "EmbeddingService": "app.services.embedding_service",
        "ExtractionError": "app.services.ocr_service",
        "OCRService": "app.services.ocr_service",
        "VectorService": "app.services.vector_service",
    }
    if name in module_map:
        module = importlib.import_module(module_map[name])
        return getattr(module, name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


__all__ = ["ChunkingService", "DocumentService", "EmbeddingService", "ExtractionError", "IngestionResult", "OCRService", "VectorService"]
