from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status
from sqlalchemy.orm import Session

from app.config import get_settings
from app.database import get_db
from app.rate_limit import limiter
from app.schemas import DocumentListResponse, DocumentResponse
from app.services.chunking_service import ChunkingService
from app.services.document_service import DocumentService
from app.services.embedding_service import EmbeddingService
from app.services.ocr_service import OCRService
from app.services.vector_service import VectorService

router = APIRouter(prefix="/api/documents", tags=["documents"])
ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt"}


@router.get("", response_model=DocumentListResponse)
def list_documents(db: Session = Depends(get_db)):
    service = _build_document_service()
    docs = service.list_documents(db)
    return DocumentListResponse(items=docs, total=len(docs))


@router.post("/upload", response_model=DocumentResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("10/minute")
async def upload_document(request: Request, file: UploadFile = File(...), db: Session = Depends(get_db)):
    filename = file.filename or "untitled"
    ext = Path(filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=f"Unsupported file type '{ext}'. Allowed extensions: {', '.join(sorted(ALLOWED_EXTENSIONS))}.",
        )

    settings = get_settings()
    max_bytes = settings.max_upload_size_mb * 1024 * 1024
    file_bytes = await file.read()
    if len(file_bytes) > max_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"File exceeds maximum allowed size of {settings.max_upload_size_mb} MB.",
        )

    content_type = file.content_type or "application/octet-stream"
    service = _build_document_service()
    result = service.ingest(file_bytes, filename, content_type, db)
    if result.errors:
        raise HTTPException(status_code=status.HTTP_422_UNPROCESSABLE_ENTITY, detail=result.errors[0])
    return result.document


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(document_id: int, db: Session = Depends(get_db)):
    service = _build_document_service()
    deleted = service.delete_document(document_id, db)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")


def _build_document_service() -> DocumentService:
    ocr = OCRService()
    chunking = ChunkingService()
    embedding = EmbeddingService()
    vector = VectorService(embedding.dimension)
    return DocumentService(ocr, chunking, embedding, vector)
