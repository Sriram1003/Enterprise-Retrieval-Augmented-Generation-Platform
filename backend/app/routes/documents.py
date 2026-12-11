from __future__ import annotations

from app.auth import WorkspaceAccess, workspace_access

from pathlib import Path
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile as StarletteUploadFile
from starlette.exceptions import HTTPException as StarletteHTTPException
from app.protection import ResourceError
from app.services.file_validation import filename_type
from app.workers import pool
from app.models.document import Document
from sqlalchemy import func

from fastapi import APIRouter, Depends, File, HTTPException, Request, UploadFile, status, Query, Header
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
from app.durable import enqueue, public_job
from app.models.job import IngestionJob

router = APIRouter(prefix="/api/documents", tags=["documents"])
ALLOWED_EXTENSIONS = {".pdf", ".docx", ".txt"}


@router.get("", response_model=DocumentListResponse)
def list_documents(limit: int = Query(50, ge=1, le=50), offset: int = Query(0, ge=0, le=100000), db: Session = Depends(get_db), access: WorkspaceAccess = Depends(workspace_access)):
    service = _build_document_service()
    docs = service.list_documents(db, access, limit, offset)
    if docs:
        states = {j.document_id: j.state.lower() for j in db.query(IngestionJob).filter(
            IngestionJob.document_id.in_([d.id for d in docs]), IngestionJob.workspace_id == access.workspace_id).all()}
        for doc in docs:
            doc.job_state = states.get(doc.id)
    total = db.query(func.count(Document.id)).filter(Document.workspace_id == access.workspace_id, Document.owner_id.isnot(None)).scalar() or 0
    return DocumentListResponse(items=docs, total=total)


@router.post("/upload", status_code=status.HTTP_202_ACCEPTED)
async def upload_document(request: Request, db: Session = Depends(get_db), access: WorkspaceAccess = Depends(workspace_access),
                          idempotency_key: str | None = Header(default=None, alias='Idempotency-Key')):
    if len(request.headers.getlist('idempotency-key')) > 1:
        raise ResourceError('invalid_idempotency_key', 'Send one idempotency key.', 400)
    try:
        async with request.form(max_files=1, max_fields=0, max_part_size=65536) as form:
            file = form.get('file')
            if not isinstance(file, StarletteUploadFile) or len(form) != 1:
                raise ResourceError('invalid_multipart', 'Upload exactly one document in the file field.', 400)
            filename = file.filename or ''
            content_type = filename_type(filename)
            max_bytes = get_settings().max_upload_size_mb * 1024 * 1024
            file_bytes = await file.read(max_bytes + 1)
            if len(file_bytes) > max_bytes:
                raise ResourceError('file_too_large', 'Document exceeds the configured file size limit.', 413)
            job, replayed = await run_in_threadpool(enqueue, file_bytes, filename, access, db, idempotency_key)
            result = public_job(job)
            result['replayed'] = replayed
            return result
    except StarletteHTTPException as exc:
        if exc.status_code == 400:
            raise ResourceError('invalid_multipart', 'Invalid multipart upload. Send exactly one file.', 400) from None
        raise


@router.get('/limits')
def upload_limits(access: WorkspaceAccess = Depends(workspace_access)):
    s = get_settings()
    return {'max_upload_bytes': s.max_upload_size_mb * 1024 * 1024,
            'max_workspace_documents': s.max_workspace_documents,
            'max_workspace_storage_bytes': s.max_workspace_storage_mb * 1024 * 1024}


@router.get('/jobs/{job_id}')
def job_status(job_id: str, db: Session = Depends(get_db), access: WorkspaceAccess = Depends(workspace_access)):
    job = db.query(IngestionJob).filter_by(id=job_id, workspace_id=access.workspace_id).first()
    document = db.get(Document, job.document_id) if job else None
    if job is None or document is None or document.workspace_id != access.workspace_id or document.owner_id != job.user_id:
        raise HTTPException(status_code=404, detail='Job not found')
    return public_job(job)


@router.delete("/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(document_id: int, db: Session = Depends(get_db), access: WorkspaceAccess = Depends(workspace_access)):
    service = _build_document_service()
    deleted = service.delete_document(document_id, db, access)
    if not deleted:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Document not found")


def _build_document_service() -> DocumentService:
    ocr = OCRService()
    chunking = ChunkingService()
    embedding = EmbeddingService()
    vector = VectorService(embedding.dimension)
    return DocumentService(ocr, chunking, embedding, vector)
