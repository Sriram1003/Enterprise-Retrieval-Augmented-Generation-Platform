from __future__ import annotations

import uuid
from datetime import datetime, timezone
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.orm import Session
from sqlalchemy import func
from app.protection import ResourceError, quota_lock, log_failure
from app.services.file_validation import filename_type
from app.workers import check_deadline

from app.config import get_settings
from app.auth import WorkspaceAccess
from app.models.document import Chunk, Document, IngestionStatus
from app.models.job import DeletionJournal, IngestionJob
from app.schemas import DocumentResponse
from app.services.chunking_service import ChunkingService
from app.services.embedding_service import EmbeddingService
from app.services.ocr_service import OCRService, ExtractionError
from app.services.vector_service import VectorService

settings = get_settings()


@dataclass
class IngestionResult:
    document: DocumentResponse
    chunks_count: int
    errors: list[str] = field(default_factory=list)


class DocumentService:
    def __init__(
        self,
        ocr: OCRService,
        chunking: ChunkingService,
        embedding: EmbeddingService,
        vector: VectorService,
    ) -> None:
        self._ocr = ocr
        self._chunking = chunking
        self._embedding = embedding
        self._vector = vector

    def ingest(self, file_bytes: bytes, original_filename: str, content_type: str, db: Session, access: WorkspaceAccess) -> IngestionResult:
        access.require(db)
        content_type = filename_type(original_filename)
        if len(file_bytes) > settings.max_upload_size_mb * 1024 * 1024:
            raise ResourceError("file_too_large", "Document exceeds the configured file size limit.", 413)
        ext = Path(original_filename).suffix.lower()
        stored = f"{uuid.uuid4().hex}{ext}"
        file_path = settings.upload_dir / stored

        doc = Document(
            workspace_id=access.workspace_id, owner_id=access.user_id,
            original_filename=original_filename,
            stored_filename=stored,
            content_type=content_type,
            file_size=len(file_bytes),
            status=IngestionStatus.PROCESSING,
        )
        with quota_lock:
            count, size = db.query(func.count(Document.id), func.coalesce(func.sum(Document.file_size), 0)).filter(Document.workspace_id == access.workspace_id).one()
            if count >= settings.max_workspace_documents or size + len(file_bytes) > settings.max_workspace_storage_mb * 1024 * 1024:
                raise ResourceError('workspace_quota', 'Workspace document or storage quota is full. Delete documents before uploading.', 409)
            db.add(doc)
            db.commit()
            db.flush()

        errors: list[str] = []
        try:
            file_path.write_bytes(file_bytes)
            check_deadline()
            pages, used_ocr = self._ocr.extract(file_path, content_type)
            doc.used_ocr = used_ocr
            doc.extracted_text_length = sum(len(text) for _, text in pages)
            db.flush()

            check_deadline()
            if doc.extracted_text_length > settings.max_extracted_chars:
                raise ResourceError('text_limit', 'Extracted text limit exceeded.')
            text_chunks = self._chunking.chunk(pages)
            if len(text_chunks) > settings.max_document_chunks:
                raise ResourceError('chunk_limit', 'Document has too many chunks. Split it into smaller files.')
            if not text_chunks:
                raise ResourceError('empty_document', 'Document contains no readable text.')
            db_chunks: list[Chunk] = []
            for tc in text_chunks:
                chunk = Chunk(document_id=doc.id, chunk_text=tc.text, chunk_position=tc.position, token_count=tc.token_count)
                db.add(chunk)
                db_chunks.append(chunk)
            db.commit()

            texts = [c.chunk_text for c in db_chunks]
            vectors = self._embedding.embed(texts)
            metadata = [
                {
                    "workspace_id": access.workspace_id,
                    "owner_id": access.user_id,
                    "document_id": doc.id,
                    "document_name": original_filename,
                    "chunk_id": c.id,
                    "chunk_position": c.chunk_position,
                    "text": c.chunk_text,
                    "vector": vectors[i].tolist(),
                }
                for i, c in enumerate(db_chunks)
            ]
            check_deadline()
            vector_ids = self._vector.add(vectors, metadata)
            check_deadline()

            for i, chunk in enumerate(db_chunks):
                chunk.vector_id = vector_ids[i]

            doc.status = IngestionStatus.COMPLETED
            doc.completed_at = datetime.now(timezone.utc)
            db.commit()

            return IngestionResult(document=DocumentResponse.model_validate(doc), chunks_count=len(db_chunks))

        except Exception as exc:
            db.rollback()
            safe = exc if isinstance(exc, ResourceError) else ResourceError('ingestion_failed', 'Document ingestion failed. Please retry with a supported document.')
            log_failure(safe.code, exc)
            doc.status = IngestionStatus.FAILED
            doc.error_message = safe.message
            doc.file_size = 0
            try:
                db.commit()
            finally:
                file_path.unlink(missing_ok=True)
            # SQL is failed before cleanup; even stale vectors cannot pass retrieval validation.
            try:
                self._vector.delete_by_document(doc.id, access.workspace_id)
            except Exception as cleanup_error:
                log_failure('vector_cleanup_failed', cleanup_error)
            raise safe from None

    def list_documents(self, db: Session, access: WorkspaceAccess, limit: int = 50, offset: int = 0) -> list[DocumentResponse]:
        access.require(db)
        docs = db.query(Document).filter(Document.workspace_id == access.workspace_id, Document.owner_id.isnot(None)).order_by(Document.created_at.desc(), Document.id.desc()).offset(offset).limit(min(max(limit, 1), 50)).all()
        return [DocumentResponse.model_validate(d) for d in docs]

    def delete_document(self, document_id: int, db: Session, access: WorkspaceAccess) -> bool:
        access.require(db)
        doc = db.query(Document).filter(Document.id == document_id, Document.workspace_id == access.workspace_id, Document.owner_id.isnot(None)).first()
        if not doc:
            return False
        job = db.query(IngestionJob).filter_by(document_id=document_id).first()
        if (doc.status in {IngestionStatus.PENDING, IngestionStatus.PROCESSING} or
                (job and job.state in {'QUEUED', 'PROCESSING', 'INDEXING', 'VERIFYING'})):
            raise ResourceError('document_busy', 'Document is still processing. Retry deletion after it finishes.', 409)
        from app.durable import _file_path
        journal = db.get(DeletionJournal, document_id)
        if journal and journal.workspace_id != access.workspace_id:
            raise ResourceError('ownership_inconsistent', 'Deletion needs operator recovery.', 409)
        if journal is None:
            journal = DeletionJournal(document_id=document_id, workspace_id=access.workspace_id, state='pending')
            db.add(journal)
        doc.status = IngestionStatus.DELETING
        db.commit()  # retrieval stops before external deletion begins
        try:
            self._vector.delete_by_document(document_id, access.workspace_id)
            _file_path(doc).unlink(missing_ok=True)
            if job: db.delete(job)
            db.delete(journal)
            db.delete(doc)
            db.commit()
        except Exception as exc:
            db.rollback()
            journal = db.get(DeletionJournal, document_id)
            if journal:
                journal.state, journal.error_code = 'repair_required', 'deletion_incomplete'
                db.commit()
            log_failure('deletion_incomplete', exc)
            raise ResourceError('deletion_incomplete', 'Deletion needs operator recovery.', 503) from None
        return True
