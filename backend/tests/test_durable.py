"""Isolated durable lifecycle and offline backup/restore tests."""
import hashlib
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
from unittest.mock import MagicMock

import jwt
import numpy as np
import pytest
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.backup import create, restore, verify
from app.config import get_settings
from app.durable import claim, recover_expired, renew, utcnow
from app.durable import transition
from app.durable import enqueue
from app.durable import prune_terminal_jobs
from app.auth import WorkspaceAccess
from app.migrations import upgrade
from app.models import Document, IngestionStatus
from app.models.identity import Membership, User, Workspace
from app.models.job import DeletionJournal, IngestionJob
from app.protection import ResourceError
from app.reconcile import inspect as inspect_storage, repair as repair_storage
from app.services.chunking_service import ChunkingService
from app.services.document_service import DocumentService
from app.services.ocr_service import OCRService


def _upload(client, data=b'This is valid document content.', name='sample.txt', key=None):
    headers = {'Idempotency-Key': key} if key else {}
    return client.post('/api/documents/upload', files={'file': (name, data, 'text/plain')}, headers=headers)


def _mock_service(monkeypatch):
    embed = MagicMock()
    embed.embed.side_effect = lambda texts: [np.zeros(384) for _ in texts]
    vector = MagicMock()
    vector.add.side_effect = lambda vecs, meta: [m['chunk_id'] for m in meta]
    vector.get_metadata.side_effect = lambda ids, ws: [dict(m, vector_id=m['chunk_id']) for m in vector.add.call_args.args[1]]
    service = DocumentService(OCRService(), ChunkingService(), embed, vector)
    monkeypatch.setattr('app.routes.documents._build_document_service', lambda: service)
    return service


def test_accepted_job_status_and_authorization(authorized_client):
    c = authorized_client
    response = _upload(c)
    assert response.status_code == 202
    job = response.json()
    assert job['state'] == 'queued' and job['attempts'] == 0
    assert c.get(f"/api/documents/jobs/{job['id']}").json()['document_id'] == job['document_id']
    assert c.get(f"/api/documents/jobs/{job['id']}", headers={'X-Workspace-ID': '2'}).status_code == 403
    claims = c.test_claims | {'sub': 'B'}
    other = jwt.encode(claims, c.test_key, algorithm='RS256', headers={'kid': 'test-key'})
    assert c.get(f"/api/documents/jobs/{job['id']}", headers={
        'Authorization': 'Bearer ' + other, 'X-Workspace-ID': '2'}).status_code == 404
    with c.test_factory() as db:
        doc = db.get(Document, job['document_id'])
        assert doc.status == IngestionStatus.PENDING
        assert (get_settings().upload_dir / doc.stored_filename).read_bytes() == b'This is valid document content.'


def test_idempotent_replay_conflict_and_queue_ceiling(authorized_client, monkeypatch):
    c = authorized_client
    first = _upload(c, key='upload-1')
    assert first.status_code == 202
    replay = _upload(c, key='upload-1')
    assert replay.status_code == 202 and replay.json()['id'] == first.json()['id'] and replay.json()['replayed']
    assert _upload(c, b'Different data', key='upload-1').status_code == 409
    monkeypatch.setattr(get_settings(), 'max_queued_jobs', 1)
    assert _upload(c, key='upload-2').status_code == 429
    with c.test_factory() as db:
        assert db.query(IngestionJob).count() == 1
        assert db.query(Document).count() == 1


def test_account_workspace_and_upload_storage_limits(authorized_client, monkeypatch):
    c = authorized_client
    with c.test_factory() as db:
        db.query(Membership).filter_by(user_id=1, workspace_id=1).one().role = 'owner'
        db.commit()
    monkeypatch.setattr(get_settings(), 'max_account_workspaces', 1)
    assert c.post('/api/workspaces', json={'name': 'extra'}).status_code == 409
    monkeypatch.setattr(get_settings(), 'max_account_storage_mb', 1)
    assert _upload(c, b'a' * 600000).status_code == 202
    assert _upload(c, b'b' * 600000).status_code == 409


def test_concurrent_enqueue_reserves_one_document(authorized_client, monkeypatch):
    c = authorized_client
    monkeypatch.setattr(get_settings(), 'max_workspace_documents', 1)
    def submit():
        with c.test_factory() as db:
            try:
                return enqueue(b'Safe text for concurrent test.', 'parallel.txt', WorkspaceAccess(1, 1), db)[0].id
            except ResourceError as exc:
                return exc.code
    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: submit(), range(2)))
    assert len([x for x in results if x != 'workspace_quota']) == 1
    assert results.count('workspace_quota') == 1
    with c.test_factory() as db:
        assert db.query(Document).count() == 1
        assert db.query(IngestionJob).count() == 1


def test_reconciliation_reports_missing_and_orphan_files(authorized_client, monkeypatch, tmp_path):
    c = authorized_client
    monkeypatch.setattr('app.reconcile.SessionLocal', c.test_factory)
    monkeypatch.setattr(get_settings(), 'qdrant_path', tmp_path / 'isolated-vectors')
    get_settings().qdrant_path.mkdir()
    response = _upload(c)
    with c.test_factory() as db:
        doc = db.get(Document, response.json()['document_id'])
        path = get_settings().upload_dir / doc.stored_filename
    assert inspect_storage(1)['issues'] == []
    path.unlink()
    (get_settings().upload_dir / ('f' * 32 + '.txt')).write_text('orphan')
    result = inspect_storage()
    assert {'source_missing', 'orphan_file'} <= {x['code'] for x in result['issues']}
    repair_storage(1, response.json()['document_id'], 'quarantine')
    with c.test_factory() as db:
        assert db.get(Document, response.json()['document_id']).status == IngestionStatus.RECOVERY_REQUIRED


def test_claim_renew_expiry_and_stale_fence(authorized_client):
    c = authorized_client
    job_id = _upload(c).json()['id']
    with c.test_factory() as db:
        claimed = claim(db, 'worker-A')
        assert claimed and claimed[0] == job_id
        assert claim(db, 'worker-B') is None
        assert renew(db, job_id, claimed[1], 'worker-A')
        job = db.get(IngestionJob, job_id)
        job.lease_until = utcnow() - timedelta(seconds=1)
        db.commit()
        assert not renew(db, job_id, claimed[1], 'worker-A')
        assert recover_expired(db) == 1
        assert job.state == 'QUEUED' and job.version > claimed[1]
        assert not renew(db, job_id, claimed[1], 'worker-A')


def test_legal_state_transitions(authorized_client):
    c = authorized_client
    job_id = _upload(c).json()['id']
    with c.test_factory() as db:
        job = db.get(IngestionJob, job_id)
        with pytest.raises(ValueError, match='Illegal'):
            transition(job, 'COMPLETED')
        assert job.state == 'QUEUED'


def test_retry_exhaustion_and_backoff(authorized_client, monkeypatch):
    c = authorized_client
    service = _mock_service(monkeypatch)
    monkeypatch.setattr(service._ocr, 'extract', MagicMock(side_effect=RuntimeError('transient parser failure')))
    response = _upload(c)
    for attempt in range(1, 4):
        c.run_queued_job()
        with c.test_factory() as db:
            job = db.get(IngestionJob, response.json()['id'])
            assert job.attempts == attempt
            assert job.state == ('FAILED' if attempt == 3 else 'QUEUED')
            if attempt < 3:
                assert job.next_run_at > utcnow()
                job.next_run_at = utcnow() - timedelta(seconds=1)
                db.commit()


def test_complete_verifies_vectors_and_replay_does_not_duplicate(authorized_client, monkeypatch):
    c = authorized_client
    service = _mock_service(monkeypatch)
    response = _upload(c, key='stable-job')
    c.run_queued_job()
    assert c.get(f"/api/documents/jobs/{response.json()['id']}").json()['state'] == 'completed'
    assert _upload(c, key='stable-job').json()['replayed']
    assert service._vector.add.call_count == 1
    with c.test_factory() as db:
        doc = db.get(Document, response.json()['document_id'])
        assert doc.status == IngestionStatus.COMPLETED
        assert doc.chunks and all(chunk.vector_id == chunk.id for chunk in doc.chunks)


def test_completed_idempotency_history_expires_without_deleting_document(authorized_client, monkeypatch):
    c = authorized_client
    _mock_service(monkeypatch)
    first = _upload(c, key='retained-key').json()
    c.run_queued_job()
    monkeypatch.setattr(get_settings(), 'job_retention_days', 1)
    with c.test_factory() as db:
        job = db.get(IngestionJob, first['id'])
        job.updated_at = utcnow() - timedelta(days=2)
        db.commit()
        assert prune_terminal_jobs(db) == 1
        assert db.get(Document, first['document_id']).status == IngestionStatus.COMPLETED
    second = _upload(c, key='retained-key')
    assert second.status_code == 202 and second.json()['id'] != first['id']


def test_incomplete_deletion_journal_and_retry(authorized_client, monkeypatch):
    c = authorized_client
    service = _mock_service(monkeypatch)
    response = _upload(c)
    c.run_queued_job()
    doc_id = response.json()['document_id']
    service._vector.delete_by_document.side_effect = [RuntimeError('private upstream text'), None]
    failed = c.delete(f'/api/documents/{doc_id}')
    assert failed.status_code == 503 and 'private upstream text' not in failed.text
    with c.test_factory() as db:
        assert db.get(Document, doc_id).status == IngestionStatus.DELETING
        assert db.get(DeletionJournal, doc_id).state == 'repair_required'
    assert c.delete(f'/api/documents/{doc_id}').status_code == 204
    with c.test_factory() as db:
        assert db.get(Document, doc_id) is None
        assert db.get(DeletionJournal, doc_id) is None
    assert not list(get_settings().upload_dir.iterdir())


def test_offline_backup_restore_and_corruption(tmp_path, monkeypatch):
    settings = get_settings()
    db_path = tmp_path / 'source.sqlite3'
    uploads = tmp_path / 'uploads'
    vectors = tmp_path / 'vectors'
    uploads.mkdir(); vectors.mkdir()
    monkeypatch.setattr(settings, 'database_url', 'sqlite:///' + str(db_path))
    monkeypatch.setattr(settings, 'upload_dir', uploads)
    monkeypatch.setattr(settings, 'qdrant_path', vectors)
    target = create_engine(settings.database_url)
    upgrade(target)
    factory = sessionmaker(target)
    content = b'Synthetic private document for backup rehearsal.'
    stored = 'a' * 32 + '.txt'
    (uploads / stored).write_bytes(content)
    with factory() as db:
        db.add_all([User(id=11, issuer='https://example.invalid', subject='synthetic'), Workspace(id=12, name='isolated')])
        db.flush(); db.add(Membership(user_id=11, workspace_id=12, role='owner'))
        doc = Document(id=13, workspace_id=12, owner_id=11, original_filename='test.txt',
                       stored_filename=stored, content_type='text/plain', file_size=len(content),
                       status=IngestionStatus.COMPLETED)
        db.add(doc); db.flush()
        from app.models.document import Chunk
        db.add(Chunk(id=14, document_id=13, chunk_text='Synthetic text', chunk_position=1,
                     token_count=2, vector_id=14))
        db.add(IngestionJob(id='00000000-0000-0000-0000-000000000001', document_id=13,
                            workspace_id=12, user_id=11, state='COMPLETED', stage='completed',
                            attempts=1, max_attempts=3, version=1, fingerprint='b'*64,
                            checksum=hashlib.sha256(content).hexdigest()))
        db.add(Document(id=15, workspace_id=12, owner_id=11, original_filename='queued.txt',
                        stored_filename='b' * 32 + '.txt', content_type='text/plain', file_size=5,
                        status=IngestionStatus.PENDING))
        db.add(Document(id=16, workspace_id=None, owner_id=None, original_filename='legacy.txt',
                        stored_filename='c' * 32 + '.txt', content_type='text/plain', file_size=6,
                        status=IngestionStatus.COMPLETED))
        db.commit()
    (uploads / ('b' * 32 + '.txt')).write_bytes(b'queue')
    client = QdrantClient(path=str(vectors), force_disable_check_same_thread=True)
    client.create_collection('documents', vectors_config=VectorParams(size=384, distance=Distance.COSINE))
    client.upsert('documents', [PointStruct(id=14, vector=[0.0] * 383 + [1.0], payload={
        'chunk_id': 14, 'document_id': 13, 'workspace_id': 12, 'owner_id': 11})])
    client.close(); target.dispose()
    backup = tmp_path / 'backup'
    created = create(backup)
    assert created['verification']['vector_dimensions'] == 384
    assert created['verification']['legacy_quarantine_count'] == 1
    assert created['verification']['incomplete_documents_inaccessible'] == 1
    assert verify(backup)['completed_vector_count'] == 1
    restored = restore(backup, tmp_path / 'restored')
    print(json.dumps({'synthetic_backup_seconds': created['elapsed_seconds'],
                      'synthetic_restore_seconds': restored['elapsed_seconds']}))
    assert restored['verification']['completed_vector_count'] == 1
    assert (tmp_path / 'restored.verification.json').is_file()
    with pytest.raises(FileExistsError): restore(backup, tmp_path / 'restored')
    (backup / 'uploads' / stored).write_bytes(b'corrupted')
    with pytest.raises(ValueError, match='checksum'):
        verify(backup)


def test_revision_one_upgrades_additively(tmp_path):
    from sqlalchemy import text
    from app.migrations import require_current_schema
    target = create_engine('sqlite:///' + str(tmp_path / 'revision.db'))
    upgrade(target)
    with target.begin() as db:
        db.execute(text('DROP TABLE ingestion_jobs'))
        db.execute(text('DROP TABLE deletion_journal'))
        db.execute(text('DELETE FROM rag_schema_version WHERE version=2'))
    upgrade(target); require_current_schema(target)
    with target.connect() as db:
        assert db.execute(text('SELECT MAX(version) FROM rag_schema_version')).scalar() == 2
        assert db.execute(text('SELECT COUNT(*) FROM ingestion_jobs')).scalar() == 0
    target.dispose()


@pytest.mark.parametrize('stage,exit_code', [('file_before_sql', 91), ('after_sql', 92), ('after_vector', 93)])
def test_real_process_crash_boundaries(tmp_path, monkeypatch, stage, exit_code):
    """A separate Python process dies abruptly; its disposable stores are inspected."""
    script = r'''
import os, sys
from contextlib import nullcontext
import numpy as np
from app.auth import WorkspaceAccess
from app.database import SessionLocal, engine
from app.migrations import upgrade
from app.models.identity import User, Workspace, Membership
from app.durable import enqueue, claim, dispatcher
from app.services.document_service import DocumentService
from app.services.ocr_service import OCRService
from app.services.chunking_service import ChunkingService
from app.services.vector_service import VectorService
from app.workers import pool
upgrade(engine)
with SessionLocal() as db:
    db.add_all([User(id=1,issuer='https://example.invalid',subject='crash'),Workspace(id=1,name='test')])
    db.flush(); db.add(Membership(user_id=1,workspace_id=1,role='owner')); db.commit()
with SessionLocal() as db:
    if sys.argv[1] == 'file_before_sql':
        db.commit = lambda: os._exit(91)
    if sys.argv[1] == 'after_sql':
        dispatcher.wake = lambda: os._exit(92)
    enqueue(b'Synthetic crash boundary document.', 'crash.txt', WorkspaceAccess(1,1), db)
if sys.argv[1] == 'after_vector':
    import app.routes.documents as routes
    class FakeEmbedding:
        dimension=384
        def embed(self,texts): return [np.array([0.0]*383+[1.0]) for _ in texts]
    vector=VectorService(384)
    real_add=vector.add
    def crash_after_add(vectors,metadata):
        real_add(vectors,metadata)
        os._exit(93)
    vector.add=crash_after_add
    routes._build_document_service=lambda:DocumentService(OCRService(),ChunkingService(),FakeEmbedding(),vector)
    pool.lease=lambda seconds:nullcontext()
    with SessionLocal() as db: item=claim(db)
    dispatcher.run_one(*item)
raise RuntimeError('Expected crash did not occur')
'''
    env = os.environ.copy()
    env.update({'DATABASE_URL': 'sqlite:///' + str(tmp_path / 'crash.sqlite3'),
                'UPLOAD_DIR': str(tmp_path / 'uploads'), 'QDRANT_PATH': str(tmp_path / 'vectors'),
                'QDRANT_URL': '', 'LLM_PROVIDER': 'ollama', 'MIN_FREE_DISK_MB': '1'})
    result = subprocess.run([sys.executable, '-c', script, stage], env=env,
                            capture_output=True, timeout=25, check=False)
    assert result.returncode == exit_code, result.stderr[-500:]
    target = create_engine(env['DATABASE_URL'])
    factory = sessionmaker(target)
    with factory() as db:
        docs = db.query(Document).all()
        jobs = db.query(IngestionJob).all()
        if stage == 'file_before_sql':
            assert not docs and not jobs
            assert len(list((tmp_path / 'uploads').iterdir())) == 1
        elif stage == 'after_sql':
            assert len(docs) == len(jobs) == 1
            assert jobs[0].state == 'QUEUED'
            assert (tmp_path / 'uploads' / docs[0].stored_filename).exists()
        else:
            assert len(docs) == len(jobs) == 1
            assert jobs[0].state == 'INDEXING' and docs[0].status == IngestionStatus.PENDING
            vector_store = QdrantClient(path=str(tmp_path / 'vectors'), force_disable_check_same_thread=True)
            try:
                assert vector_store.get_collection('documents').points_count == 1
            finally:
                vector_store.close()
            jobs[0].lease_until = utcnow() - timedelta(seconds=1)
            db.commit()
            assert recover_expired(db) == 1
            assert jobs[0].state == 'RECOVERY_REQUIRED'
            assert docs[0].status == IngestionStatus.RECOVERY_REQUIRED
    target.dispose()
