from __future__ import annotations

import re
import time

from rank_bm25 import BM25Okapi
from sqlalchemy import or_
from sqlalchemy.orm import Session

from app.auth import WorkspaceAccess
from app.models.document import Chunk, Document, IngestionStatus
from app.models.search import SearchEvent
from app.schemas import RetrievedChunk, SourceCitation
from app.services.embedding_service import EmbeddingService
from app.services.query_intelligence import plan_query
from app.services.vector_service import VectorService
from app.services.model_cache import rerank
from app.workers import active_worker, remote

_TOKENS = re.compile(r"[\w][\w./:+#-]*", re.UNICODE)


def _tokens(value: str) -> list[str]:
    return [token.casefold() for token in _TOKENS.findall(value)]


def _like_literal(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


class SearchService:
    def __init__(self, embedding: EmbeddingService, vector: VectorService) -> None:
        self._embedding = embedding
        self._vector = vector
        self._cross_encoder = None

    def search(self, query: str, top_k: int, db: Session, access: WorkspaceAccess,
               history: list[dict[str, str]] | None = None) -> tuple[list[RetrievedChunk], list[SourceCitation], float]:
        access.require(db)
        start = time.perf_counter()
        plan = plan_query(query, history)
        if plan.ambiguous or not plan.terms:
            return self._finish([], query, top_k, db, access, start)

        query_vector = self._embedding.embed([plan.retrieval_query])[0]
        vector_ids, vector_scores = self._vector.search(query_vector, min(top_k * 3, 60), access.workspace_id)
        metadata = {m.get("vector_id"): m for m in self._vector.get_metadata(vector_ids, access.workspace_id)} if vector_ids else {}

        scoped = db.query(Chunk, Document).join(Document).filter(
            Document.workspace_id == access.workspace_id,
            Document.owner_id.isnot(None),
            Document.status == IngestionStatus.COMPLETED,
            Chunk.vector_id.isnot(None),
        )
        candidates: dict[int, RetrievedChunk] = {}
        dense_ranks: dict[int, int] = {}
        if vector_ids:
            rows = scoped.filter(Chunk.vector_id.in_(vector_ids)).all()
            by_vector = {chunk.vector_id: (chunk, document) for chunk, document in rows}
            for rank, (vid, score) in enumerate(zip(vector_ids, vector_scores)):
                meta = metadata.get(vid)
                row = by_vector.get(vid)
                if not meta or not row or meta.get("workspace_id") != access.workspace_id:
                    continue
                chunk, document = row
                if (meta.get("chunk_id") != chunk.id or meta.get("document_id") != document.id
                        or meta.get("owner_id") != document.owner_id):
                    continue
                candidates[chunk.id] = self._result(chunk, document, float(score))
                dense_ranks[chunk.id] = rank

        terms = plan.terms[:6]
        matches = or_(*(Chunk.chunk_text.ilike(f"%{_like_literal(term)}%", escape="\\") for term in terms))
        for chunk, document in scoped.filter(matches).limit(60).all():
            candidates.setdefault(chunk.id, self._result(chunk, document, 0.0))

        retrieved = list(candidates.values())
        exact_terms = [term for term in plan.terms if any(char.isdigit() for char in term) or "_" in term]
        if exact_terms and not all(any(term in item.text.casefold() for item in retrieved) for term in exact_terms):
            return self._finish([], query, top_k, db, access, start)
        # A single-part exact-ID question should not be displaced by generic lexical hits.
        # Multi-part questions retain chunks supporting their other parts.
        if exact_terms and len(plan.parts) == 1:
            retrieved = [item for item in retrieved if any(term in item.text.casefold() for term in exact_terms)]
        if retrieved:
            scores = self._bm25_score(plan.retrieval_query, retrieved)
            for item in retrieved:
                item.keyword_score = scores.get(item.chunk_id, 0.0)
            lexical = sorted((r for r in retrieved if r.keyword_score > 0), key=lambda r: (-r.keyword_score, r.chunk_id))
            lexical_ranks = {item.chunk_id: rank for rank, item in enumerate(lexical)}
            fused = []
            for item in retrieved:
                score = 0.0
                if item.chunk_id in dense_ranks:
                    score += 1.0 / (60 + dense_ranks[item.chunk_id] + 1)
                if item.chunk_id in lexical_ranks:
                    score += 1.0 / (60 + lexical_ranks[item.chunk_id] + 1)
                fused.append((score, item))
            fused.sort(key=lambda pair: (-pair[0], pair[1].chunk_id))
            retrieved = [item for _, item in fused[:min(max(top_k * 3, 10), 60)]]
            pairs = [[plan.retrieval_query, item.text] for item in retrieved]
            cross_scores = remote("rerank", pairs) if active_worker.get() else (
                self._cross_encoder.predict(pairs) if self._cross_encoder else rerank(pairs))
            for item, score in zip(retrieved, cross_scores):
                item.similarity_score = float(score)
            retrieved.sort(key=lambda r: (-r.similarity_score, r.chunk_id))
            distinct, overflow, seen_docs = [], [], set()
            for item in retrieved:
                (overflow if item.document_id in seen_docs else distinct).append(item)
                seen_docs.add(item.document_id)
            retrieved = (distinct + overflow)[:top_k]
        return self._finish(retrieved, query, top_k, db, access, start)

    @staticmethod
    def _result(chunk: Chunk, document: Document, score: float) -> RetrievedChunk:
        return RetrievedChunk(document_id=document.id, document_name=document.original_filename,
                              chunk_id=chunk.id, chunk_position=chunk.chunk_position,
                              page_number=chunk.chunk_position if document.content_type == "application/pdf" else None,
                              similarity_score=score, text=chunk.chunk_text, keyword_score=0.0)

    @staticmethod
    def _bm25_score(query: str, chunks: list[RetrievedChunk]) -> dict[int, float]:
        corpus = [_tokens(c.text) for c in chunks]
        if not corpus:
            return {}
        scores = BM25Okapi(corpus).get_scores(_tokens(query))
        return {chunk.chunk_id: float(score) for chunk, score in zip(chunks, scores)}

    @staticmethod
    def _finish(retrieved: list[RetrievedChunk], query: str, top_k: int, db: Session,
                access: WorkspaceAccess, start: float) -> tuple[list[RetrievedChunk], list[SourceCitation], float]:
        sources = [SourceCitation(**r.model_dump(exclude={"text", "keyword_score"})) for r in retrieved]
        latency = (time.perf_counter() - start) * 1000
        avg = sum(r.similarity_score for r in retrieved) / max(len(retrieved), 1)
        db.add(SearchEvent(workspace_id=access.workspace_id, owner_id=access.user_id, query=query,
                           top_k=top_k, result_count=len(retrieved), latency_ms=latency, average_similarity=avg))
        db.commit()
        return retrieved, sources, latency
