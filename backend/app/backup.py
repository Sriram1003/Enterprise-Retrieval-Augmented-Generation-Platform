"""Operator-only offline SQLite + embedded Qdrant backup and isolated restore.

Run from backend with its intended environment. Never point it at the live
destination. No application credentials or private environment files are copied.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

from app.config import get_settings
from app.storage_lock import StorageLock, sqlite_path


def _hash(path: Path):
    h = hashlib.sha256()
    with path.open('rb') as stream:
        while block := stream.read(1048576): h.update(block)
    return h.hexdigest()


def _files(root: Path):
    for path in sorted(root.rglob('*')):
        if path.is_symlink(): raise ValueError('Symlink in backup set')
        if path.is_file() and path.name != 'manifest.json': yield path


def _reject_links(root: Path):
    if root.is_symlink(): raise ValueError('Symlink in backup source')
    if root.is_dir():
        for path in root.rglob('*'):
            if path.is_symlink(): raise ValueError('Symlink in backup source')


def _restrict(path: Path):
    if os.name != 'nt': path.chmod(0o700 if path.is_dir() else 0o600)


def _inspect(root: Path):
    """Read the copied data only. Return safe counts, never document text."""
    db_path = root / 'database.sqlite3'
    con = sqlite3.connect(f'file:{db_path}?mode=ro', uri=True)
    try:
        if con.execute('PRAGMA quick_check').fetchone()[0] != 'ok':
            raise ValueError('SQLite integrity check failed')
        revision = con.execute('SELECT MAX(version) FROM rag_schema_version').fetchone()[0]
        if revision != 2: raise ValueError('Unsupported schema revision')
        docs = con.execute('SELECT id, workspace_id, owner_id, stored_filename, file_size, status FROM documents').fetchall()
        chunks = con.execute('SELECT id, document_id, vector_id FROM chunks').fetchall()
        jobs = con.execute('SELECT document_id, state, checksum FROM ingestion_jobs').fetchall()
    finally: con.close()
    known = {int(row[0]): row for row in docs}
    job_by_doc = {int(row[0]): row for row in jobs}
    expected = {}
    quarantined = 0
    for doc_id, workspace_id, owner_id, stored, size, status in docs:
        if workspace_id is None or owner_id is None:
            quarantined += 1
            continue
        if status == 'COMPLETED':
            path = root / 'uploads' / stored
            if Path(stored).name != stored or path.is_symlink() or not path.is_file() or path.stat().st_size != size:
                raise ValueError('Completed document original is missing or changed')
            job = job_by_doc.get(doc_id)
            if job and _hash(path) != job[2]: raise ValueError('Completed document checksum mismatch')
            if job and job[1] != 'COMPLETED': raise ValueError('Completed document job mismatch')
    for chunk_id, doc_id, vector_id in chunks:
        doc = known.get(doc_id)
        if not doc: raise ValueError('Orphaned SQL chunk')
        if doc[5] == 'COMPLETED' and doc[1] is not None and doc[2] is not None:
            if vector_id is None: raise ValueError('Completed chunk missing vector identifier')
            if vector_id in expected: raise ValueError('Duplicate vector mapping')
            expected[vector_id] = (chunk_id, doc_id, doc[1], doc[2])
    vector_root = root / 'vectors'
    dimensions = None
    seen = set()
    orphan_points = 0
    if any(vector_root.iterdir()):
        from qdrant_client import QdrantClient
        client = QdrantClient(path=str(vector_root), force_disable_check_same_thread=True)
        try:
            if client.collection_exists('documents'):
                info = client.get_collection('documents')
                dimensions = info.config.params.vectors.size
                offset = None
                while True:
                    points, offset = client.scroll('documents', limit=256, offset=offset,
                                                   with_payload=True, with_vectors=False)
                    for point in points:
                        match = expected.get(point.id)
                        if match:
                            payload = point.payload or {}
                            if (payload.get('chunk_id'), payload.get('document_id'),
                                payload.get('workspace_id'), payload.get('owner_id')) != match:
                                raise ValueError('Completed vector ownership or mapping mismatch')
                            seen.add(point.id)
                        else: orphan_points += 1
                    if offset is None: break
        finally: client.close()
    if seen != set(expected): raise ValueError('Completed document vectors are missing')
    if dimensions is not None:
        configured = 1536 if get_settings().llm_provider == 'openai' else 384
        if dimensions != configured: raise ValueError('Vector dimension does not match configured embedding model')
    return {'schema_revision': revision, 'document_count': len(docs), 'chunk_count': len(chunks),
            'completed_vector_count': len(seen), 'orphan_vector_count': orphan_points,
            'legacy_quarantine_count': quarantined, 'vector_dimensions': dimensions,
            'incomplete_documents_inaccessible': sum(status != 'COMPLETED' for *_, status in docs)}


def verify(backup_dir: Path):
    backup_dir = backup_dir.resolve()
    if (backup_dir / 'manifest.json').is_symlink(): raise ValueError('Symlink manifest')
    manifest = json.loads((backup_dir / 'manifest.json').read_text(encoding='utf-8'))
    if manifest.get('format') != 1 or not isinstance(manifest.get('files'), dict):
        raise ValueError('Unsupported backup manifest')
    expected_model = 'text-embedding-3-small' if get_settings().llm_provider == 'openai' else 'BAAI/bge-small-en-v1.5'
    if manifest.get('embedding_model') != expected_model or manifest.get('collection') != 'documents':
        raise ValueError('Backup embedding configuration mismatch')
    listed = set(manifest['files'])
    if any(not isinstance(name, str) or name.startswith('/') or '\\' in name or
           any(part in ('', '.', '..') for part in name.split('/')) for name in listed):
        raise ValueError('Invalid backup component path')
    found = {str(p.relative_to(backup_dir)).replace('\\', '/') for p in _files(backup_dir)}
    if listed != found: raise ValueError('Backup has missing or unexpected files')
    for name, entry in manifest['files'].items():
        path = (backup_dir / name).resolve()
        if not path.is_relative_to(backup_dir) or not path.is_file() or path.is_symlink():
            raise ValueError('Invalid backup component')
        if path.stat().st_size != entry['size'] or _hash(path) != entry['sha256']:
            raise ValueError('Backup component checksum mismatch')
    observed = _inspect(backup_dir)
    if observed != manifest['verification']: raise ValueError('Backup metadata mismatch')
    return observed


def create(destination: Path):
    started = time.monotonic()
    destination = destination.resolve()
    s = get_settings()
    if s.qdrant_url: raise RuntimeError('Offline backup supports embedded Qdrant only')
    sources = [sqlite_path(), s.upload_dir.resolve(), s.qdrant_path.resolve()]
    if destination.exists(): raise FileExistsError('Backup destination already exists')
    if any(destination == item or destination.is_relative_to(item) for item in sources):
        raise ValueError('Backup destination cannot be within application storage')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with StorageLock():
        if not sources[0].is_file(): raise FileNotFoundError('SQLite database is missing')
        for source in sources: _reject_links(source)
        temp = Path(tempfile.mkdtemp(prefix='.rag-backup-', dir=destination.parent))
        _restrict(temp)
        try:
            (temp / 'uploads').mkdir(); (temp / 'vectors').mkdir()
            source = sqlite3.connect(f'file:{sources[0]}?mode=ro', uri=True)
            target = sqlite3.connect(temp / 'database.sqlite3')
            try: source.backup(target)
            finally: source.close(); target.close()
            if sources[1].exists(): shutil.copytree(sources[1], temp / 'uploads', dirs_exist_ok=True)
            if sources[2].exists(): shutil.copytree(sources[2], temp / 'vectors', dirs_exist_ok=True)
            for item in temp.rglob('*'): _restrict(item)
            verification = _inspect(temp)
            manifest = {'format': 1, 'created_at': datetime.now(timezone.utc).isoformat(),
                        'embedding_model': ('text-embedding-3-small' if s.llm_provider == 'openai' else
                                            'BAAI/bge-small-en-v1.5'),
                        'collection': 'documents',
                        'verification': verification, 'files': {
                            str(p.relative_to(temp)).replace('\\', '/'): {'size': p.stat().st_size, 'sha256': _hash(p)}
                            for p in _files(temp)}}
            (temp / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
            _restrict(temp / 'manifest.json')
            verify(temp)
            temp.rename(destination)
        except Exception:
            shutil.rmtree(temp)
            raise
    return {'destination': str(destination), 'verification': verification,
            'elapsed_seconds': round(time.monotonic() - started, 3)}


def restore(source: Path, destination: Path):
    started = time.monotonic()
    source, destination = source.resolve(), destination.resolve()
    if destination.exists(): raise FileExistsError('Restore destination already exists')
    if destination == source or destination.is_relative_to(source):
        raise ValueError('Restore destination cannot be within backup')
    expected = verify(source)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temp = Path(tempfile.mkdtemp(prefix='.rag-restore-', dir=destination.parent))
    try:
        shutil.copytree(source, temp, dirs_exist_ok=True)
        observed = verify(temp)
        if observed != expected: raise ValueError('Restored data verification mismatch')
        for item in temp.rglob('*'): _restrict(item)
        temp.rename(destination)
    except Exception:
        shutil.rmtree(temp)
        raise
    report = {'restored_to': str(destination), 'verification': observed,
              'elapsed_seconds': round(time.monotonic() - started, 3)}
    report_path = destination.with_name(destination.name + '.verification.json')
    report_path.write_text(json.dumps(report, indent=2), encoding='utf-8')
    _restrict(report_path)
    return report


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description='Offline local backup and isolated restore')
    sub = parser.add_subparsers(dest='operation', required=True)
    for operation in ('create', 'restore', 'verify'):
        command = sub.add_parser(operation)
        if operation == 'restore': command.add_argument('source', type=Path)
        command.add_argument('destination', type=Path)
    args = parser.parse_args()
    result = (create(args.destination) if args.operation == 'create' else
              restore(args.source, args.destination) if args.operation == 'restore' else
              verify(args.destination))
    print(json.dumps(result, indent=2, default=str))
