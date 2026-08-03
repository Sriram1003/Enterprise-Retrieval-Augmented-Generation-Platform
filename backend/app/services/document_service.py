from __future__ import annotations

import uuid
from datetime import datetime, timezone
from dataclasses import dataclass, field
from pathlib import Path

from sqlalchemy.orm import Session

from app.config import get_settings
from app.models.document import Chunk, Document, IngestionStatus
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

    def ingest(self, file_bytes: bytes, original_filename: str, content_type: str, db: Session) -> IngestionResult:
        ext = Path(original_filename).suffix.lower()
        stored = f"{uuid.uuid4().hex}{ext}"
        file_path = settings.upload_dir / stored
        file_path.write_bytes(file_bytes)

        doc = Document(
            original_filename=original_filename,
            stored_filename=stored,
            content_type=content_type,
            file_size=len(file_bytes),
            status=IngestionStatus.PROCESSING,
        )
        db.add(doc)
        db.commit()
        db.flush()

        errors: list[str] = []
        try:
            pages, used_ocr = self._ocr.extract(file_path, content_type)
            doc.used_ocr = used_ocr
            doc.extracted_text_length = sum(len(text) for _, text in pages)
            db.flush()

            text_chunks = self._chunking.chunk(pages)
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
                    "document_id": doc.id,
                    "document_name": original_filename,
                    "chunk_id": c.id,
                    "chunk_position": c.chunk_position,
                    "text": c.chunk_text,
                    "vector": vectors[i].tolist(),
                }
                for i, c in enumerate(db_chunks)
            ]
            vector_ids = self._vector.add(vectors, metadata)

            for i, chunk in enumerate(db_chunks):
                chunk.vector_id = vector_ids[i]

            doc.status = IngestionStatus.COMPLETED
            doc.completed_at = datetime.now(timezone.utc)
            db.commit()

            return IngestionResult(document=DocumentResponse.model_validate(doc), chunks_count=len(db_chunks))

        except (ExtractionError, Exception) as exc:
            db.rollback()
            doc.status = IngestionStatus.FAILED
            doc.error_message = str(exc)
            db.commit()
            errors.append(str(exc))
            return IngestionResult(document=DocumentResponse.model_validate(doc), chunks_count=0, errors=errors)

    def list_documents(self, db: Session) -> list[DocumentResponse]:
        docs = db.query(Document).order_by(Document.created_at.desc()).all()
        return [DocumentResponse.model_validate(d) for d in docs]

    def delete_document(self, document_id: int, db: Session) -> bool:
        doc = db.query(Document).filter(Document.id == document_id).first()
        if not doc:
            return False
        self._vector.delete_by_document(document_id)
        file_path = settings.upload_dir / doc.stored_filename
        if file_path.exists():
            file_path.unlink()
        db.delete(doc)
        db.commit()
        return True
