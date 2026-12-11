"""Offline, bounded storage inspection; explicit scoped repair only."""
from __future__ import annotations

import argparse
import json
from pathlib import Path

from qdrant_client import QdrantClient
from sqlalchemy import func

from app.config import get_settings
from app.database import SessionLocal
from app.durable import _file_path, recover_expired
from app.models.document import Chunk, Document, IngestionStatus
from app.models.job import DeletionJournal, IngestionJob
from app.storage_lock import StorageLock


def inspect(workspace_id: int | None = None, document_id: int | None = None, batch_size: int = 100):
    if not 1 <= batch_size <= 500: raise ValueError('Batch size must be 1..500')
    if get_settings().qdrant_url: raise RuntimeError('Offline reconciliation supports embedded Qdrant only')
    class Issues(list):
        total = 0
        def append(self, item):
            self.total += 1
            if len(self) < 1000: super().append(item)
    issues = Issues()
    counts = {'documents': 0, 'jobs': 0, 'vectors': 0, 'orphan_vectors': 0,
              'orphan_files': 0, 'legacy_quarantined': 0}
    expected_vectors = set()
    found_vectors = set()
    known_files = set()
    s = get_settings()
    with SessionLocal() as db:
        query = db.query(Document).order_by(Document.id)
        if workspace_id is not None: query = query.filter(Document.workspace_id == workspace_id)
        if document_id is not None: query = query.filter(Document.id == document_id)
        cursor = 0
        while True:
            batch = query.filter(Document.id > cursor).limit(batch_size).all()
            if not batch: break
            for doc in batch:
                cursor = doc.id; counts['documents'] += 1
                if doc.workspace_id is None or doc.owner_id is None:
                    counts['legacy_quarantined'] += 1
                    continue
                job = db.query(IngestionJob).filter_by(document_id=doc.id).first()
                if job:
                    counts['jobs'] += 1
                    if job.workspace_id != doc.workspace_id or job.user_id != doc.owner_id:
                        issues.append({'document_id': doc.id, 'code': 'ownership_mismatch'})
                    if job.state in {'PROCESSING','INDEXING','VERIFYING'} and job.lease_until:
                        from app.durable import utcnow
                        if job.lease_until <= utcnow(): issues.append({'document_id': doc.id, 'code': 'expired_lease'})
                    if doc.status == IngestionStatus.COMPLETED and job.state != 'COMPLETED':
                        issues.append({'document_id': doc.id, 'code': 'status_mismatch'})
                elif doc.status in {IngestionStatus.PENDING, IngestionStatus.PROCESSING}:
                    issues.append({'document_id': doc.id, 'code': 'stale_record'})
                if doc.status == IngestionStatus.DELETING:
                    issues.append({'document_id': doc.id, 'code': 'deletion_incomplete'})
                try:
                    path = _file_path(doc)
                    known_files.add(path.name)
                    if not path.is_file(): issues.append({'document_id': doc.id, 'code': 'source_missing'})
                except Exception:
                    issues.append({'document_id': doc.id, 'code': 'source_path_invalid'})
                chunks = db.query(Chunk).filter_by(document_id=doc.id).all()
                ids = [c.vector_id for c in chunks if c.vector_id is not None]
                if doc.status == IngestionStatus.COMPLETED:
                    expected_vectors.update(ids)
                if len(ids) != len(set(ids)) or (doc.status == IngestionStatus.COMPLETED and len(ids) != len(chunks)):
                    issues.append({'document_id': doc.id, 'code': 'chunk_mapping'})
        if not s.qdrant_url and s.qdrant_path.exists():
            client = QdrantClient(path=str(s.qdrant_path), force_disable_check_same_thread=True)
            try:
                if client.collection_exists('documents'):
                    offset = None
                    while True:
                        points, offset = client.scroll('documents', limit=batch_size, offset=offset,
                                                       with_payload=True, with_vectors=False)
                        for point in points:
                            payload = point.payload or {}
                            ws, doc_id = payload.get('workspace_id'), payload.get('document_id')
                            if workspace_id is not None and ws != workspace_id: continue
                            if document_id is not None and doc_id != document_id: continue
                            counts['vectors'] += 1
                            found_vectors.add(point.id)
                            chunk = db.query(Chunk).filter_by(vector_id=point.id).first()
                            doc = db.get(Document, doc_id) if isinstance(doc_id, int) else None
                            if not chunk or not doc or chunk.document_id != doc_id:
                                counts['orphan_vectors'] += 1
                                issues.append({'document_id': doc_id if isinstance(doc_id, int) else None,
                                               'code': 'orphan_vector'})
                            elif (doc.workspace_id != ws or doc.owner_id != payload.get('owner_id') or
                                  chunk.id != payload.get('chunk_id')):
                                issues.append({'document_id': doc_id, 'code': 'vector_ownership_or_mapping'})
                        if offset is None: break
            finally: client.close()
        for vector_id in sorted(expected_vectors - found_vectors):
            issues.append({'vector_id': vector_id, 'code': 'vector_missing'})
        if workspace_id is None and document_id is None:
            for path in s.upload_dir.iterdir():
                if path.is_file() and path.name not in known_files:
                    counts['orphan_files'] += 1
                    issues.append({'code': 'orphan_file'})
    return {'counts': counts, 'issues': list(issues), 'issues_truncated': issues.total > 1000}


def repair(workspace_id: int, document_id: int, action: str):
    if workspace_id < 1 or document_id < 1: raise ValueError('Explicit positive workspace/document IDs required')
    if action not in {'quarantine', 'finish_delete'}: raise ValueError('Unsupported repair action')
    with SessionLocal() as db:
        doc = db.query(Document).filter_by(id=document_id, workspace_id=workspace_id).first()
        if not doc or doc.owner_id is None: raise ValueError('Owned scoped document not found')
        if action == 'quarantine':
            if doc.status == IngestionStatus.DELETING: raise ValueError('Deletion requires finish_delete')
            doc.status = IngestionStatus.RECOVERY_REQUIRED
            job = db.query(IngestionJob).filter_by(document_id=doc.id).first()
            if job:
                job.state, job.stage, job.error_code = 'RECOVERY_REQUIRED', 'recovery_required', 'operator_quarantine'
                job.lease_owner, job.lease_until = None, None
                job.version += 1
            db.commit()
        else:
            journal = db.get(DeletionJournal, doc.id)
            if doc.status != IngestionStatus.DELETING or not journal or journal.workspace_id != workspace_id:
                raise ValueError('No durable deletion journal for scoped document')
            from app.services.vector_service import VectorService
            from app.services.embedding_service import EmbeddingService
            VectorService(EmbeddingService().dimension).delete_by_document(doc.id, workspace_id)
            _file_path(doc).unlink(missing_ok=True)
            job = db.query(IngestionJob).filter_by(document_id=doc.id).first()
            if job: db.delete(job)
            db.delete(journal)
            db.delete(doc)
            db.commit()
    return {'workspace_id': workspace_id, 'document_id': document_id, 'action': action, 'result': 'done'}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Offline reconciliation; reporting is default')
    parser.add_argument('--workspace-id', type=int)
    parser.add_argument('--document-id', type=int)
    parser.add_argument('--batch-size', type=int, default=100)
    parser.add_argument('--repair', choices=['quarantine', 'finish_delete'])
    args = parser.parse_args()
    with StorageLock():
        if args.repair:
            if not args.workspace_id or not args.document_id: parser.error('Repair needs workspace and document IDs')
            result = repair(args.workspace_id, args.document_id, args.repair)
        else:
            result = inspect(args.workspace_id, args.document_id, args.batch_size)
    print(json.dumps(result, indent=2))
