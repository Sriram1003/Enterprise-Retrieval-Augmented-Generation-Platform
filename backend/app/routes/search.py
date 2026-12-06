from __future__ import annotations

import time

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.rate_limit import limiter
from app.schemas import SearchRequest, SearchResponse
from app.services.embedding_service import EmbeddingService
from app.services.rag_service import RAGService
from app.services.search_service import SearchService
from app.services.vector_service import VectorService

router = APIRouter(prefix="/api/search", tags=["search"])


@router.post("", response_model=SearchResponse)
@limiter.limit("20/minute")
def search(request: Request, req: SearchRequest, db: Session = Depends(get_db)):
    embedding = EmbeddingService()
    vector = VectorService(embedding.dimension)
    search_svc = SearchService(embedding, vector)
    rag = RAGService()

    retrieved, sources, retrieval_latency = search_svc.search(req.query, req.top_k, db)
    if not retrieved:
        return SearchResponse(
            answer="The uploaded documents do not contain sufficient information.",
            sources=[],
            retrieved_chunks=[],
            latency_ms=retrieval_latency,
        )

    start = time.perf_counter()
    answer, _ = rag.generate(req.query, retrieved, req.chat_history)
    synthesis_latency = (time.perf_counter() - start) * 1000

    return SearchResponse(
        answer=answer,
        sources=sources,
        retrieved_chunks=retrieved,
        latency_ms=round(retrieval_latency + synthesis_latency, 2),
    )
