from __future__ import annotations

from fastapi import APIRouter, Depends, File, UploadFile, HTTPException, status
from sqlalchemy.orm import Session

from app.database import get_db
from app.schemas import DocumentListResponse, DocumentResponse
from app.services.chunking_service import ChunkingService
from app.services.document_service import DocumentService
from app.services.embedding_service import EmbeddingService
from app.services.ocr_service import OCRService
from app.services.vector_service import VectorService

router = APIRouter(prefix="/api/documents", tags=["documents"])


@router.get("", response_model=DocumentListResponse)
def list_documents(db: Session = Depends(get_db)):
    service = _build_document_service()
    docs = service.list_documents(db)
    return DocumentListResponse(items=docs, total=len(docs))


@router.post("/upload", response_model=DocumentResponse, status_code=status.HTTP_201_CREATED)
async def upload_document(file: UploadFile = File(...), db: Session = Depends(get_db)):
    content_type = file.content_type or "application/octet-stream"
    file_bytes = await file.read()
    service = _build_document_service()
    result = service.ingest(file_bytes, file.filename or "untitled", content_type, db)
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
