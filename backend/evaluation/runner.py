"""Offline evaluation of the actual SearchService with synthetic SQL and mocked models.

Run from backend: python -m evaluation.runner
No project database, Qdrant path, model cache, provider or network is touched.
"""

from __future__ import annotations

import json
from statistics import mean, median
from time import perf_counter

import numpy as np
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.auth import WorkspaceAccess
from app.database import Base
from app.models import Chunk, Document, IngestionStatus, Membership, User, Workspace
from app.services.rag_service import RAGService
from app.services.search_service import SearchService
from evaluation.dataset import CASES, DOCUMENTS


def retrieval_metrics(retrieved: list[int], relevant: list[int]) -> dict[str, float]:
    """Precision denominator is k; recall and MRR are zero on an empty result."""
    gold = set(relevant)
    metrics = {}
    for k in (1, 3, 5):
        hits = len(set(retrieved[:k]) & gold)
        metrics[f"precision_at_{k}"] = hits / k
        metrics[f"recall_at_{k}"] = hits / len(gold) if gold else 0.0
    metrics["reciprocal_rank"] = next((1 / rank for rank, item in enumerate(retrieved, 1) if item in gold), 0.0)
    return metrics


class _Embedding:
    def embed(self, texts):
        return [np.zeros(384, dtype=np.float32) for _ in texts]


class _Vector:
    def __init__(self, case):
        self.case = case
        self.docs = {item["id"]: item for item in DOCUMENTS}

    def search(self, _query_vector, top_k, _workspace_id):
        ids = self.case["dense_candidates"][:top_k]
        return ids, [1 - rank * 0.01 for rank in range(len(ids))]

    def get_metadata(self, ids, _workspace_id):
        return [
            {"vector_id": doc_id, "chunk_id": doc_id, "document_id": doc_id,
             "workspace_id": self.docs[doc_id]["workspace"], "owner_id": 1 if self.docs[doc_id]["workspace"] == 1 else 2}
            for doc_id in ids
        ]


class _Reranker:
    def predict(self, pairs):
        # Stable synthetic ranking; not a neural relevance or quality score.
        return [1.0 for _ in pairs]


def _seed(db: Session):
    db.add_all([User(id=1, issuer="synthetic", subject="a"), User(id=2, issuer="synthetic", subject="b"),
                Workspace(id=1, name="A"), Workspace(id=2, name="B")])
    db.flush()
    db.add_all([Membership(user_id=1, workspace_id=1, role="owner"),
                Membership(user_id=2, workspace_id=2, role="owner")])
    for item in DOCUMENTS:
        owner = 1 if item["workspace"] == 1 else (2 if item["workspace"] == 2 else None)
        db.add(Document(id=item["id"], workspace_id=item["workspace"], owner_id=owner,
                        original_filename=item["name"], stored_filename=f"synthetic-{item['id']}.txt",
                        content_type="text/plain", file_size=len(item["text"]),
                        status=IngestionStatus(item["status"])))
        db.flush()
        db.add(Chunk(id=item["id"], document_id=item["id"], chunk_text=item["text"],
                     chunk_position=1, token_count=len(item["text"].split()), vector_id=item["id"]))
    db.commit()


def run_evaluation() -> dict:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    records = []
    with Session(engine) as db:
        _seed(db)
        for case in CASES:
            service = SearchService(_Embedding(), _Vector(case))
            service._cross_encoder = _Reranker()
            started = perf_counter()
            chunks, _, retrieval_ms = service.search(
                case["question"], 5, db, WorkspaceAccess(
                    1 if case["authorized_workspace"] == 1 else 2,
                    case["authorized_workspace"]), case["history"])
            retrieved = [chunk.chunk_id for chunk in chunks]
            leakage = sum(chunk.document_id not in {
                item["id"] for item in DOCUMENTS if item["workspace"] == case["authorized_workspace"]
                and item["status"] == "completed"} for chunk in chunks)
            answer = None
            cited = []
            pre_llm_refusal = not chunks
            mock_refusal = None
            response_ms = None
            if chunks and case["mock_answer"] is not None:
                rag = RAGService()
                rag._call_llm = lambda _prompt: case["mock_answer"]
                answer, sources = rag.generate(case["question"], chunks, case["history"])
                cited = [source.chunk_id for source in sources]
                mock_refusal = not sources and "sufficient" in answer.casefold()
                response_ms = (perf_counter() - started) * 1000
            records.append({
                "id": case["id"], "category": case["category"], "retrieved": retrieved,
                "relevant": case["expected_relevant_chunks"], "metrics": retrieval_metrics(retrieved, case["expected_relevant_chunks"]),
                "expected_refusal": case["expected_refusal"], "pre_llm_refusal": pre_llm_refusal,
                "mock_response_refusal": mock_refusal,
                "mock_answer": answer, "cited_chunk_ids": cited, "expected_citation_references": case["expected_citation_references"],
                "citation_identity_valid": all(item in retrieved for item in cited),
                "leakage_count": leakage, "retrieval_latency_ms": round(retrieval_ms, 3),
                "mock_response_latency_ms": round(response_ms, 3) if response_ms is not None else None,
            })
    engine.dispose()
    positive = [r for r in records if r["relevant"]]
    supported = [r for r in records if not r["expected_refusal"]]
    unsupported = [r for r in records if r["expected_refusal"]]
    timings = sorted(r["retrieval_latency_ms"] for r in records)
    cited = [source for r in records for source in r["cited_chunk_ids"]]
    summary = {
        "mode": "synthetic_sql_mocked_embedding_vector_reranker_llm",
        "case_count": len(records), "retrieval_positive_denominator": len(positive),
        "unsupported_denominator": len(unsupported),
        "retrieval": {name: round(mean(r["metrics"][name] for r in positive), 4) for name in (
            "precision_at_1", "precision_at_3", "precision_at_5",
            "recall_at_1", "recall_at_3", "recall_at_5", "reciprocal_rank")},
        "pre_llm_unsupported_refusal_rate": round(
            sum(r["pre_llm_refusal"] for r in unsupported) / len(unsupported), 4),
        "incorrect_pre_llm_refusal_rate": round(
            sum(r["pre_llm_refusal"] for r in supported) / len(supported), 4),
        "citation_identity_validity": (sum(item in r["retrieved"] for r in records for item in r["cited_chunk_ids"])
                                       / len(cited)) if cited else None,
        "citation_returned_count": len(cited),
        "cross_workspace_leakage_count": sum(r["leakage_count"] for r in records),
        "retrieval_latency_ms_median": round(median(timings), 3),
        "retrieval_latency_ms_max": round(max(timings), 3),
        "real_model_response_latency_ms": None,
    }
    return {"summary": summary, "cases": records}


if __name__ == "__main__":
    print(json.dumps(run_evaluation(), indent=2))
