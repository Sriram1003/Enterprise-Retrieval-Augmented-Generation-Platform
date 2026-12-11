"""Single-process, SQLite-backed ingestion dispatcher and fenced job lifecycle."""
from __future__ import annotations

import hashlib
import os
import shutil
import threading
import time
import uuid
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path

from sqlalchemy import func, update
from sqlalchemy.orm import Session

from app.auth import WorkspaceAccess
from app.config import get_settings
from app.database import SessionLocal
from app.models.document import Chunk, Document, IngestionStatus
from app.models.job import IngestionJob
from app.protection import ResourceError, log_failure, quota_lock
from app.services.file_validation import filename_type, validate_file
from app.workers import pool, check_deadline


ACTIVE = {'PROCESSING', 'INDEXING', 'VERIFYING'}
TERMINAL = {'COMPLETED', 'FAILED', 'RECOVERY_REQUIRED'}
TRANSITIONS = {
    'QUEUED': {'PROCESSING'},
    'PROCESSING': {'QUEUED', 'INDEXING', 'FAILED', 'RECOVERY_REQUIRED'},
    'INDEXING': {'VERIFYING', 'RECOVERY_REQUIRED'},
    'VERIFYING': {'COMPLETED', 'RECOVERY_REQUIRED'},
    'COMPLETED': set(), 'FAILED': set(), 'RECOVERY_REQUIRED': set(),
}
LEASE_OWNER = uuid.uuid4().hex


def transition(job: IngestionJob, state: str):
    if state not in TRANSITIONS.get(job.state, set()):
        raise ValueError('Illegal ingestion state transition')
    job.state, job.stage = state, state.lower()


def utcnow():
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _free_space(size: int):
    s = get_settings()
    for folder in (s.upload_dir, s.qdrant_path):
        folder.mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(folder).free < s.min_free_disk_mb * 1048576 + 3 * size:
            raise ResourceError('disk_capacity', 'Storage capacity is low. Ask the operator to free space.', 507)


def _file_path(doc: Document) -> Path:
    # Filenames are generated UUIDs. Never follow a database value outside the upload root.
    name = doc.stored_filename
    if not re.fullmatch(r'[0-9a-f]{32}\.(pdf|docx|txt)', name):
        raise ResourceError('storage_path', 'Stored file path requires operator review.', 409)
    path = get_settings().upload_dir / name
    if path.is_symlink():
        raise ResourceError('storage_path', 'Stored file path requires operator review.', 409)
    return path


def enqueue(data: bytes, filename: str, access: WorkspaceAccess, db: Session,
            idempotency_key: str | None = None):
    access.require(db)
    s = get_settings()
    content_type = filename_type(filename)
    if not data or len(data) > s.max_upload_size_mb * 1048576:
        raise ResourceError('file_too_large', 'Document is empty or exceeds the upload limit.', 413)
    if idempotency_key is not None and (not 1 <= len(idempotency_key) <= 128 or
                                    not all(c.isascii() and (c.isalnum() or c in '-_') for c in idempotency_key)):
        raise ResourceError('invalid_idempotency_key', 'Invalid idempotency key.', 400)
    checksum = hashlib.sha256(data).hexdigest()
    fingerprint = hashlib.sha256((filename + '\0' + content_type + '\0' + checksum).encode()).hexdigest()
    with quota_lock:
        if idempotency_key:
            prior = db.query(IngestionJob).filter_by(workspace_id=access.workspace_id, user_id=access.user_id,
                                                      idempotency_key=idempotency_key).first()
            if prior:
                if prior.fingerprint != fingerprint:
                    raise ResourceError('idempotency_conflict', 'This idempotency key was used for another upload.', 409)
                return prior, True
        queued = db.query(func.count(IngestionJob.id)).filter(IngestionJob.state == 'QUEUED').scalar() or 0
        workspace_queued = db.query(func.count(IngestionJob.id)).filter_by(workspace_id=access.workspace_id, state='QUEUED').scalar() or 0
        if queued >= s.max_queued_jobs or workspace_queued >= s.max_workspace_queued_jobs:
            raise ResourceError('queue_full', 'Ingestion queue is full. Retry shortly.', 429, 10)
        count, size = db.query(func.count(Document.id), func.coalesce(func.sum(Document.file_size), 0)).filter(
            Document.workspace_id == access.workspace_id).one()
        if count >= s.max_workspace_documents or size + len(data) > s.max_workspace_storage_mb * 1048576:
            raise ResourceError('workspace_quota', 'Workspace document or storage quota is full.', 409)
        account_size = db.query(func.coalesce(func.sum(Document.file_size), 0)).filter(
            Document.owner_id == access.user_id).scalar() or 0
        if account_size + len(data) > s.max_account_storage_mb * 1048576:
            raise ResourceError('account_quota', 'Account upload storage quota is full.', 409)
        _free_space(len(data))
        name = uuid.uuid4().hex + Path(filename).suffix.lower()
        path = s.upload_dir / name
        # O_EXCL prevents a collision or symlink redirection. fsync before SQL acceptance.
        sql_started = False
        try:
            with path.open('xb') as output:
                output.write(data)
                output.flush()
                os.fsync(output.fileno())
            validate_file(path)
            sql_started = True
            doc = Document(workspace_id=access.workspace_id, owner_id=access.user_id,
                           original_filename=filename, stored_filename=name, content_type=content_type,
                           file_size=len(data), status=IngestionStatus.PENDING)
            db.add(doc)
            db.flush()
            job = IngestionJob(id=str(uuid.uuid4()), document_id=doc.id, workspace_id=access.workspace_id,
                               user_id=access.user_id, state='QUEUED', stage='queued', attempts=0,
                               max_attempts=s.max_ingestion_attempts, version=0,
                               idempotency_key=idempotency_key, fingerprint=fingerprint, checksum=checksum)
            db.add(job)
            db.commit()
        except Exception:
            db.rollback()
            # Once SQL work began, commit outcome can be ambiguous. Preserve the
            # original for offline reconciliation instead of losing accepted data.
            if not sql_started:
                path.unlink(missing_ok=True)
            raise
    dispatcher.wake()
    return job, False


def public_job(job: IngestionJob) -> dict:
    return {'id': job.id, 'document_id': job.document_id, 'state': job.state.lower(),
            'stage': job.stage, 'attempts': job.attempts, 'error_code': job.error_code,
            'created_at': job.created_at, 'updated_at': job.updated_at}


def _owned(db: Session, job_id: str, version: int, owner: str):
    return db.query(IngestionJob).filter(IngestionJob.id == job_id, IngestionJob.version == version,
        IngestionJob.lease_owner == owner, IngestionJob.lease_until > utcnow(),
        IngestionJob.state.in_(ACTIVE)).first()


def _stage(db: Session, job_id: str, version: int, owner: str, state: str):
    if state not in ACTIVE or not _owned(db, job_id, version, owner):
        raise ResourceError('lease_lost', 'Ingestion lease was lost; operator recovery is required.', 409)
    job = db.get(IngestionJob, job_id)
    transition(job, state)
    job.updated_at = utcnow()
    db.commit()


def claim(db: Session, owner: str = LEASE_OWNER):
    s = get_settings()
    candidate = db.query(IngestionJob).filter(IngestionJob.state == 'QUEUED',
        (IngestionJob.next_run_at.is_(None) | (IngestionJob.next_run_at <= utcnow()))).order_by(IngestionJob.created_at, IngestionJob.id).first()
    if not candidate:
        return None
    version = candidate.version
    changed = db.execute(update(IngestionJob).where(IngestionJob.id == candidate.id,
        IngestionJob.state == 'QUEUED', IngestionJob.version == version).values(
        state='PROCESSING', stage='processing', version=version + 1, lease_owner=owner,
        lease_until=utcnow() + timedelta(seconds=s.job_lease_seconds), heartbeat_at=utcnow(),
        attempts=IngestionJob.attempts + 1, updated_at=utcnow())).rowcount
    db.commit()
    if not changed:
        return None
    return candidate.id, version + 1


def renew(db: Session, job_id: str, version: int, owner: str = LEASE_OWNER) -> bool:
    changed = db.execute(update(IngestionJob).where(IngestionJob.id == job_id,
        IngestionJob.version == version, IngestionJob.lease_owner == owner,
        IngestionJob.lease_until > utcnow(), IngestionJob.state.in_(ACTIVE)).values(
        lease_until=utcnow() + timedelta(seconds=get_settings().job_lease_seconds),
        heartbeat_at=utcnow(), updated_at=utcnow())).rowcount
    db.commit()
    return bool(changed)


def recover_expired(db: Session):
    """Parsing can retry. Once indexing began, quarantine ambiguous writes."""
    expired = db.query(IngestionJob).filter(IngestionJob.state.in_(ACTIVE), IngestionJob.lease_until <= utcnow()).limit(100).all()
    for job in expired:
        interrupted = job.state
        doc = db.get(Document, job.document_id)
        if job.state == 'PROCESSING' and job.attempts < job.max_attempts and doc and _file_path(doc).exists():
            transition(job, 'QUEUED')
            job.next_run_at = utcnow() + timedelta(seconds=min(60, 2 ** job.attempts))
        else:
            transition(job, 'RECOVERY_REQUIRED')
            job.error_code = 'interrupted_indexing' if interrupted in {'INDEXING','VERIFYING'} else 'source_missing_or_exhausted'
            if doc: doc.status = IngestionStatus.RECOVERY_REQUIRED
        job.lease_owner = None
        job.lease_until = None
        job.version += 1
    db.commit()
    return len(expired)


def prune_terminal_jobs(db: Session):
    """Bound status/idempotency history; keep recovery cases for operators."""
    cutoff = utcnow() - timedelta(days=get_settings().job_retention_days)
    ids = [row[0] for row in db.query(IngestionJob.id).filter(
        IngestionJob.state.in_({'COMPLETED', 'FAILED'}), IngestionJob.updated_at < cutoff
    ).limit(100).all()]
    if ids:
        db.query(IngestionJob).filter(IngestionJob.id.in_(ids)).delete(synchronize_session=False)
        db.commit()
    return len(ids)


def _process(db: Session, job_id: str, version: int, owner: str):
    from app.routes.documents import _build_document_service
    job = _owned(db, job_id, version, owner)
    if not job: return
    doc = db.get(Document, job.document_id)
    if not doc or doc.workspace_id != job.workspace_id or doc.owner_id != job.user_id:
        raise ResourceError('ownership_inconsistent', 'Document ownership requires operator review.', 409)
    path = _file_path(doc)
    if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != job.checksum:
        raise ResourceError('source_missing', 'Original document is missing or changed.', 409)
    service = _build_document_service()
    with pool.lease(get_settings().ingestion_timeout_seconds):
        # Parsing work runs in the existing killable processing worker.
        pages, used_ocr = service._ocr.extract(path, doc.content_type)
        check_deadline()
        length = sum(len(text) for _, text in pages)
        if length > get_settings().max_extracted_chars:
            raise ResourceError('text_limit', 'Extracted text limit exceeded.')
        text_chunks = service._chunking.chunk(pages)
        if not text_chunks or len(text_chunks) > get_settings().max_document_chunks:
            raise ResourceError('chunk_limit', 'Document is empty or has too many chunks.')
        # A parsing retry can replace its unfinished SQL chunks; no vector write
        # occurred while the durable state was PROCESSING.
        db.query(Chunk).filter_by(document_id=doc.id).delete()
        db.flush()
        chunks = []
        for tc in text_chunks:
            chunk = Chunk(document_id=doc.id, chunk_text=tc.text,
                          chunk_position=tc.position, token_count=tc.token_count)
            db.add(chunk)
            chunks.append(chunk)
        db.flush()
        doc.extracted_text_length, doc.used_ocr = length, used_ocr
        # Chunks are durable, but no vector write has begun; parsing retries can
        # still replace these chunks safely if the lease expires now.
        if not _owned(db, job_id, version, owner):
            db.rollback()
            raise ResourceError('lease_lost', 'Ingestion lease was lost.', 409)
        db.commit()
        vectors = service._embedding.embed([c.chunk_text for c in chunks])
        metadata = [{'workspace_id': job.workspace_id, 'owner_id': job.user_id,
                     'document_id': doc.id, 'document_name': doc.original_filename,
                     'chunk_id': c.id, 'chunk_position': c.chunk_position, 'text': c.chunk_text}
                    for c in chunks]
        check_deadline()
        _stage(db, job_id, version, owner, 'INDEXING')
        vector_ids = service._vector.add(vectors, metadata)
        if vector_ids != [c.id for c in chunks]:
            raise ResourceError('vector_mapping', 'Vector mapping requires operator review.', 409)
        _stage(db, job_id, version, owner, 'VERIFYING')
        points = service._vector.get_metadata(vector_ids, job.workspace_id)
        mapped = {(p.get('vector_id'), p.get('chunk_id'), p.get('document_id'), p.get('owner_id')) for p in points}
        expected = {(c.id, c.id, doc.id, job.user_id) for c in chunks}
        if mapped != expected:
            raise ResourceError('vector_mapping', 'Vector mapping requires operator review.', 409)
        check_deadline()
        if not _owned(db, job_id, version, owner):
            raise ResourceError('lease_lost', 'Ingestion lease was lost.', 409)
        for chunk in chunks: chunk.vector_id = chunk.id
        doc.status, doc.completed_at = IngestionStatus.COMPLETED, utcnow()
        transition(job, 'COMPLETED')
        job.lease_owner, job.lease_until = None, None
        job.updated_at = utcnow()
        db.commit()


def _failure(db: Session, job_id: str, version: int, owner: str, exc: Exception):
    db.rollback()
    job = _owned(db, job_id, version, owner)
    if not job: return
    doc = db.get(Document, job.document_id)
    code = exc.code if isinstance(exc, ResourceError) else 'processing_failed'
    permanent = isinstance(exc, ResourceError) and exc.status in {400, 413, 415, 422}
    ambiguous = job.state in {'INDEXING', 'VERIFYING'} or code in {'source_missing', 'lease_lost', 'vector_mapping', 'ownership_inconsistent'}
    if ambiguous:
        transition(job, 'RECOVERY_REQUIRED')
        if doc: doc.status = IngestionStatus.RECOVERY_REQUIRED
    elif permanent or job.attempts >= job.max_attempts:
        transition(job, 'FAILED')
        if doc: doc.status = IngestionStatus.FAILED
    else:
        transition(job, 'QUEUED')
        job.next_run_at = utcnow() + timedelta(seconds=min(60, 2 ** job.attempts))
    job.error_code = code
    job.lease_owner = job.lease_until = None
    job.version += 1
    job.updated_at = utcnow()
    # Keep the original and its storage reservation until an explicit deletion.
    if doc: doc.error_message = 'Document processing did not complete.'
    db.commit()
    log_failure(code, exc)


class Dispatcher:
    def __init__(self):
        self.stop_event = threading.Event()
        self.wake_event = threading.Event()
        self.thread = None
        self.owner = LEASE_OWNER
        self.last_prune = 0.0

    def start(self):
        if self.thread and self.thread.is_alive(): return
        self.stop_event.clear()
        self.thread = threading.Thread(target=self._loop, name='rag-ingestion', daemon=True)
        self.thread.start()

    def wake(self): self.wake_event.set()

    def stop(self):
        self.stop_event.set(); self.wake_event.set()
        if self.thread: self.thread.join(get_settings().ingestion_timeout_seconds + 10)
        if self.thread and self.thread.is_alive():
            raise RuntimeError('Ingestion worker did not stop safely')
        self.thread = None

    def _loop(self):
        while not self.stop_event.is_set():
            try:
                with SessionLocal() as db:
                    recover_expired(db)
                    if time.monotonic() - self.last_prune >= 3600:
                        prune_terminal_jobs(db)
                        self.last_prune = time.monotonic()
                    claimed = claim(db, self.owner)
                if claimed:
                    self.run_one(*claimed)
                    continue
            except Exception as exc:
                log_failure('dispatcher_error', exc)
            self.wake_event.wait(1)
            self.wake_event.clear()

    def run_one(self, job_id: str, version: int):
        heartbeat_stop = threading.Event()
        def heartbeat():
            while not heartbeat_stop.wait(get_settings().job_heartbeat_seconds):
                try:
                    with SessionLocal() as db:
                        if not renew(db, job_id, version, self.owner): return
                except Exception as exc:
                    log_failure('heartbeat_failed', exc)
                    return
        beat = threading.Thread(target=heartbeat, daemon=True)
        beat.start()
        try:
            with SessionLocal() as db:
                try: _process(db, job_id, version, self.owner)
                except Exception as exc: _failure(db, job_id, version, self.owner, exc)
        finally:
            heartbeat_stop.set(); beat.join(get_settings().job_heartbeat_seconds + 1)


dispatcher = Dispatcher()
