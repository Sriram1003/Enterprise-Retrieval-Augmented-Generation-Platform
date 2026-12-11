from __future__ import annotations

import logging
from sqlalchemy import func

from app.config import get_settings
from app.protection import log_failure
from app.auth import WorkspaceAccess
from app.database import SessionLocal
from app.models import Document
from app.services.chunking_service import ChunkingService
from app.services.document_service import DocumentService
from app.services.embedding_service import EmbeddingService
from app.services.ocr_service import OCRService
from app.services.vector_service import VectorService

logger = logging.getLogger(__name__)

SAMPLE_DOCUMENTS: list[tuple[str, str]] = [
    (
        "enterprise_rag_architecture.txt",
        """Enterprise AI Semantic Search & RAG Platform — Architecture Specification

1. Overview
The platform implements a production-grade Retrieval-Augmented Generation (RAG) pipeline designed for verifiable, zero-hallucination enterprise knowledge retrieval.

2. Ingestion & Chunking Pipeline
Uploaded documents (.pdf, .docx, .txt) are processed through an OCR-capable extraction layer (pypdf, python-docx, and Tesseract OCR fallback for scanned PDFs). Extracted text is segmented into overlapping semantic chunks (512 tokens with 64-token overlap) to preserve cross-boundary context.

3. Hybrid Retrieval & Cross-Encoder Reranking
Queries are executed against a dual-stage retrieval engine:
- Dense Vector Search: BAAI/bge-small-en-v1.5 (384-dimensional embeddings) stored in Qdrant with Cosine similarity.
- Sparse Keyword Search: BM25 lexical matching for exact acronyms, IDs, and technical terms.
- Reciprocal Rank Fusion (RRF): Combines dense and sparse rankings, followed by a Cross-Encoder reranker (cross-encoder/ms-marco-MiniLM-L-6-v2) that scores the top candidates for precision.

4. Grounded Synthesis
The LLM receives only the top reranked chunks and is strictly instructed to cite every claim inline using [Document_Name, p. X] format and append a Sources & Grounding Verification Table.
""",
    ),
    (
        "enterprise_security_compliance_policy.txt",
        """Enterprise Information Security & Compliance Policy (v2.4)

1. Data Classification & Access Control
All enterprise documents are classified into Public, Internal, Confidential, or Restricted tiers. Access to Confidential and Restricted knowledge bases requires role-based access control (RBAC) and TLS 1.3 encryption in transit.

2. Upload & Input Validation Guardrails
To protect system availability and prevent resource exhaustion, all document ingestion endpoints enforce a strict maximum file size of 50 MB (HTTP 413 Payload Too Large) and restrict uploads to verified formats: .pdf, .docx, and .txt (HTTP 415 Unsupported Media Type).

3. API Rate Limiting & Quota Protection
Public search endpoints are rate-limited to 20 requests per minute per IP address, and document upload endpoints are limited to 10 requests per minute per IP address.

4. Auditability & Zero-Hallucination Standard
Every AI-generated response in regulated workflows must be traceable to exact source quotes and page numbers. Unverified claims or external extrapolations are prohibited under Section 4.2 of the AI Governance Standard.
""",
    ),
]


def seed_sample_documents(access: WorkspaceAccess) -> None:
    """Seed only an explicitly authorized workspace; never run at startup."""
    settings = get_settings()
    if not settings.seed_sample_docs:
        return

    db = SessionLocal()
    try:
        access.require(db)
        doc_count = db.query(func.count(Document.id)).filter(Document.workspace_id == access.workspace_id).scalar() or 0
        if doc_count > 0:
            logger.info("Database already contains %d document(s); skipping auto-seed.", doc_count)
            return

        ocr = OCRService()
        chunking = ChunkingService()
        embedding = EmbeddingService()
        vector = VectorService(embedding.dimension)
        service = DocumentService(ocr, chunking, embedding, vector)

        for filename, content in SAMPLE_DOCUMENTS:
            result = service.ingest(
                file_bytes=content.encode("utf-8"),
                original_filename=filename,
                content_type="text/plain",
                db=db,
                access=access,
            )
            if result.errors:
                logger.warning("Failed to seed %s: %s", filename, result.errors)
            else:
                logger.info("Seeded sample document: %s", filename)
    except Exception as exc:
        log_failure("sample_seed_failed", exc)
    finally:
        db.close()
