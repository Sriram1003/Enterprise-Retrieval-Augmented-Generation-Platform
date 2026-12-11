from __future__ import annotations

from app.auth import WorkspaceAccess, workspace_access

import time

from fastapi import APIRouter, Depends, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.rate_limit import limiter
from app.workers import pool, check_deadline
from app.config import get_settings
from app.schemas import SearchRequest, SearchResponse, SourceCitation
from app.services.embedding_service import EmbeddingService
from app.services.rag_service import RAGService
from app.services.search_service import SearchService
from app.services.vector_service import VectorService

router = APIRouter(prefix="/api/search", tags=["search"])


@router.post("", response_model=SearchResponse)
def search(request: Request, req: SearchRequest, db: Session = Depends(get_db), access: WorkspaceAccess = Depends(workspace_access)):
    with pool.lease(get_settings().search_timeout_seconds):
        embedding = EmbeddingService()
        vector = VectorService(embedding.dimension)
        search_svc = SearchService(embedding, vector)
        rag = RAGService()

        history = [message.model_dump() for message in req.chat_history]
        retrieved, _, retrieval_latency = search_svc.search(req.query, req.top_k, db, access, history)
        if not retrieved:
            return SearchResponse(
                answer="The uploaded documents do not contain sufficient information.",
                sources=[],
                retrieved_chunks=[],
                latency_ms=retrieval_latency,
            )

        start = time.perf_counter()
        answer, cited_sources = rag.generate(req.query, retrieved, history)
        allowed = {(chunk.document_id, chunk.chunk_id): SourceCitation(**chunk.model_dump(exclude={"text", "keyword_score"}))
                   for chunk in retrieved}
        if any((source.document_id, source.chunk_id) not in allowed for source in cited_sources):
            answer, cited_sources = "The uploaded documents do not contain sufficient verifiable information.", []
        sources = list(dict.fromkeys((source.document_id, source.chunk_id) for source in cited_sources))
        sources = [allowed[key] for key in sources]
        check_deadline()
        synthesis_latency = (time.perf_counter() - start) * 1000

        return SearchResponse(
            answer=answer,
            sources=sources,
            retrieved_chunks=retrieved,
            latency_ms=round(retrieval_latency + synthesis_latency, 2),
        )
