from __future__ import annotations

import time

import numpy as np
from rank_bm25 import BM25Okapi
from sentence_transformers import CrossEncoder
from sqlalchemy.orm import Session

from app.models.search import SearchEvent
from app.schemas import RetrievedChunk, SourceCitation
from app.services.embedding_service import EmbeddingService
from app.services.vector_service import VectorService


class SearchService:
    def __init__(self, embedding: EmbeddingService, vector: VectorService) -> None:
        self._embedding = embedding
        self._vector = vector
        self._cross_encoder = CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2")

    def search(self, query: str, top_k: int, db: Session) -> tuple[list[RetrievedChunk], list[SourceCitation], float]:
        start = time.perf_counter()
        query_vector = self._embedding.embed([query])[0]
        # Retrieve 3 times the top_k candidates for RRF reranking
        vector_ids, vector_scores = self._vector.search(query_vector, top_k * 3)

        retrieved: list[RetrievedChunk] = []
        if vector_ids:
            meta_list = self._vector.get_metadata(vector_ids)
            for idx, vid in enumerate(vector_ids):
                meta = next((m for m in meta_list if m.get("vector_id") == vid), None)
                if meta is None:
                    continue
                retrieved.append(RetrievedChunk(
                    document_id=meta["document_id"],
                    document_name=meta["document_name"],
                    chunk_id=meta["chunk_id"],
                    chunk_position=meta["chunk_position"],
                    similarity_score=float(vector_scores[idx]),
                    text=meta["text"],
                    keyword_score=0.0,
                ))

        if retrieved:
            # --- BEGIN RRF LOGIC ---
            # 1. Rank by dense vector score
            retrieved.sort(key=lambda r: r.similarity_score, reverse=True)
            vector_ranks = {r.chunk_id: idx for idx, r in enumerate(retrieved)}

            # 2. Rank by sparse BM25 score
            bm25_scores = self._bm25_score(query, retrieved)
            for r in retrieved:
                r.keyword_score = bm25_scores.get(r.chunk_id, 0.0)
            
            retrieved_bm25_sorted = sorted(retrieved, key=lambda r: r.keyword_score, reverse=True)
            bm25_ranks = {r.chunk_id: idx for idx, r in enumerate(retrieved_bm25_sorted)}

            # 3. Combine using Reciprocal Rank Fusion (RRF)
            k = 60
            for r in retrieved:
                v_rank = vector_ranks[r.chunk_id]
                b_rank = bm25_ranks[r.chunk_id]
                rrf_score = (1.0 / (k + v_rank)) + (1.0 / (k + b_rank))
                r.similarity_score = rrf_score
            
            # Sort by RRF score before Cross-Encoder
            retrieved.sort(key=lambda r: r.similarity_score, reverse=True)
            # --- END RRF LOGIC ---

            # Prepare pairs of (Query, Chunk) for the Cross-Encoder
            cross_inp = [[query, r.text] for r in retrieved]
            
            # Predict similarity scores using Neural Cross-Encoder
            cross_scores = self._cross_encoder.predict(cross_inp)
            
            # Update the retrieved chunks with the neural exactness score
            for idx, score in enumerate(cross_scores):
                retrieved[idx].similarity_score = float(score)

            # Sort by Cross-Encoder score descending
            retrieved.sort(key=lambda r: r.similarity_score, reverse=True)
            
            # Final top_k cut
            retrieved = retrieved[:top_k]

        sources = [
            SourceCitation(
                document_id=r.document_id,
                document_name=r.document_name,
                chunk_id=r.chunk_id,
                chunk_position=r.chunk_position,
                similarity_score=r.similarity_score,
            )
            for r in retrieved
        ]

        latency = (time.perf_counter() - start) * 1000
        avg_sim = sum(r.similarity_score for r in retrieved) / max(len(retrieved), 1)
        event = SearchEvent(query=query, top_k=top_k, result_count=len(retrieved), latency_ms=latency, average_similarity=avg_sim)
        db.add(event)
        db.commit()
        return retrieved, sources, latency

    def _bm25_score(self, query: str, chunks: list[RetrievedChunk]) -> dict[int, float]:
        tokenized_corpus = [c.text.split() for c in chunks]
        if not tokenized_corpus:
            return {}
        bm25 = BM25Okapi(tokenized_corpus)
        tokenized_query = query.split()
        scores = bm25.get_scores(tokenized_query)
        return {chunks[i].chunk_id: float(scores[i]) for i in range(len(chunks))}
