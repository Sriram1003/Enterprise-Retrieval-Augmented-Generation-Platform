import json
import time
from unittest.mock import MagicMock

import jwt
import numpy as np
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi import HTTPException
from fastapi.testclient import TestClient
from qdrant_client import QdrantClient
from qdrant_client.models import PointStruct
from sqlalchemy import create_engine, text

from app.auth import TokenVerifier, WorkspaceAccess
from app.main import app
from app.migrations import upgrade, require_current_schema
from app.models import Document, Chunk, IngestionStatus, SearchEvent
from app.services.document_service import DocumentService
from app.services.search_service import SearchService
from app.services.vector_service import VectorService


@pytest.mark.parametrize('method,path', [('get','/api/documents'), ('post','/api/documents/upload'),
    ('delete','/api/documents/2'), ('post','/api/search'), ('get','/api/analytics'), ('get','/api/workspaces')])
def test_missing_token(method, path):
    response = getattr(TestClient(app), method)(path)
    assert response.status_code == 401


@pytest.mark.parametrize('change', [
    {'exp': 1}, {'iss': 'https://attacker.invalid'}, {'client_id': 'other'},
    {'token_use': 'id'}, {'iat': 9999999999}, {'sub': ''}, {'scope': 'openid'},
])
def test_invalid_claims(authorized_client, change):
    c = authorized_client
    token = jwt.encode(c.test_claims | change, c.test_key, algorithm='RS256', headers={'kid': 'test-key'})
    response = c.get('/api/workspaces', headers={'Authorization': 'Bearer ' + token})
    assert response.status_code == (403 if 'scope' in change else 401)


@pytest.mark.parametrize('claim', ['exp', 'sub', 'iss', 'iat', 'client_id', 'token_use', 'scope'])
def test_missing_claim(authorized_client, claim):
    c = authorized_client
    claims = c.test_claims.copy(); claims.pop(claim)
    token = jwt.encode(claims, c.test_key, algorithm='RS256', headers={'kid': 'test-key'})
    assert c.get('/api/workspaces', headers={'Authorization': 'Bearer ' + token}).status_code == 401


def test_forged_and_wrong_algorithm(authorized_client):
    c = authorized_client
    other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    for token in [jwt.encode(c.test_claims, other, algorithm='RS256', headers={'kid':'test-key'}),
                  jwt.encode(c.test_claims, 'test-secret', algorithm='HS256', headers={'kid':'test-key'}), 'broken']:
        assert c.get('/api/workspaces', headers={'Authorization':'Bearer '+token}).status_code == 401


def test_missing_configuration_fails_closed(authorized_client, monkeypatch):
    monkeypatch.setattr('app.auth.get_verifier', lambda: TokenVerifier('', '', set()))
    assert authorized_client.get('/api/workspaces').status_code == 503


def test_rotation_cache_and_unknown_kid_throttle(authorized_client, monkeypatch):
    c = authorized_client; v = c.test_verifier
    now = [100.0]
    monkeypatch.setattr('app.auth.time.monotonic', lambda: now[0])
    old_fetch = v.fetch_keys
    fetch = MagicMock(side_effect=old_fetch)
    monkeypatch.setattr(v, 'fetch_keys', fetch)
    old_token = c.headers['Authorization'].split()[1]
    v.verify(old_token); v.verify(old_token)
    assert fetch.call_count == 1
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key())); jwk.update(kid='rotated', alg='RS256')
    token = jwt.encode(c.test_claims, key, algorithm='RS256', headers={'kid':'rotated'})
    with pytest.raises(HTTPException): v.verify(token)
    assert fetch.call_count == 1
    now[0] += 11
    fetch.side_effect = None; fetch.return_value = [jwk]
    assert v.verify(token)['sub'] == 'A'
    assert fetch.call_count == 2
    with pytest.raises(HTTPException): v.verify(old_token)
    now[0] += 301
    fetch.side_effect = OSError('offline')
    with pytest.raises(HTTPException): v.verify(token)


def test_workspace_denial_and_creation(authorized_client):
    c = authorized_client
    for path in ['/api/documents', '/api/analytics']:
        assert c.get(path, headers={'X-Workspace-ID':'2'}).status_code == 403
    assert c.post('/api/search', json={'query':'secret'}, headers={'X-Workspace-ID':'2'}).status_code == 403
    assert c.delete('/api/documents/2', headers={'X-Workspace-ID':'2'}).status_code == 403
    assert c.post('/api/documents/upload', files={'file':('x.txt',b'x')}, headers={'X-Workspace-ID':'2'}).status_code == 403
    assert c.get('/api/workspaces').json() == [{'id':1,'name':'A'}]
    created = c.post('/api/workspaces', json={'name':'New','user_id':2}).json()
    assert c.get('/api/analytics', headers={'X-Workspace-ID':str(created['id'])}).status_code == 200


def add_documents(factory):
    with factory() as db:
        for doc_id, workspace, owner, status in [(1,1,1,IngestionStatus.COMPLETED), (2,2,2,IngestionStatus.COMPLETED),
                (3,None,None,IngestionStatus.COMPLETED), (4,1,1,IngestionStatus.FAILED)]:
            db.add(Document(id=doc_id, workspace_id=workspace, owner_id=owner, original_filename=f'{doc_id}.txt',
                stored_filename=f'{doc_id:032x}.txt', content_type='text/plain', file_size=10, status=status))
            db.flush()
            db.add(Chunk(id=doc_id, document_id=doc_id, chunk_text=f'Canonical text {doc_id}', chunk_position=1, token_count=3, vector_id=doc_id))
        db.add(SearchEvent(workspace_id=2, owner_id=2, query='B private query', top_k=1, result_count=1, latency_ms=99))
        db.commit()


def test_document_and_analytics_isolation(authorized_client, monkeypatch):
    c = authorized_client; add_documents(c.test_factory)
    vector = MagicMock()
    service = DocumentService(MagicMock(), MagicMock(), MagicMock(), vector)
    monkeypatch.setattr('app.routes.documents._build_document_service', lambda: service)
    assert {x['id'] for x in c.get('/api/documents').json()['items']} == {1,4}
    for doc_id in [2,3,9999]:
        response = c.delete(f'/api/documents/{doc_id}')
        assert response.status_code == 404 and response.json() == {'detail':'Document not found'}
    vector.delete_by_document.assert_not_called()
    stats = c.get('/api/analytics').json()
    assert stats['total_documents'] == 2 and stats['total_chunks'] == 2 and stats['total_searches'] == 0
    assert c.delete('/api/documents/1').status_code == 204
    vector.delete_by_document.assert_called_once_with(1, 1)
    with c.test_factory() as db:
        assert db.get(Document,2) and db.get(Document,3)


def test_sql_revalidation_before_reranking_and_llm(authorized_client, monkeypatch):
    c = authorized_client; add_documents(c.test_factory)
    vector = MagicMock()
    vector.search.return_value = ([1,2,3,4], [1.0]*4)
    vector.get_metadata.return_value = [{'workspace_id':1,'owner_id':1,'vector_id':i,'chunk_id':i,'document_id':i,'text':'UNTRUSTED'} for i in range(1,5)]
    embed = MagicMock(); embed.embed.return_value = [np.zeros(384)]
    reranker = MagicMock(); reranker.predict.return_value = [0.9]
    monkeypatch.setattr('app.services.search_service.rerank', lambda pairs: reranker.predict(pairs))
    service = SearchService(embed, vector)
    with c.test_factory() as db:
        chunks, sources, _ = service.search('Canonical', 5, db, WorkspaceAccess(1,1))
        assert [chunk.document_id for chunk in chunks] == [1]
        assert chunks[0].text == 'Canonical text 1'
        event = db.query(SearchEvent).filter_by(workspace_id=1).one()
        assert event.owner_id == 1
    vector.search.assert_called_once_with(embed.embed.return_value[0],15,1)
    reranker.predict.assert_called_once_with([['Canonical','Canonical text 1']])


def test_lexical_recall_stays_inside_workspace(authorized_client, monkeypatch):
    c = authorized_client; add_documents(c.test_factory)
    vector = MagicMock(); vector.search.return_value = ([], [])
    embed = MagicMock(); embed.embed.return_value = [np.zeros(384)]
    monkeypatch.setattr('app.services.search_service.rerank', lambda pairs: [0.9] * len(pairs))
    with c.test_factory() as db:
        chunks, sources, _ = SearchService(embed, vector).search('Canonical', 5, db, WorkspaceAccess(1,1))
    assert [chunk.chunk_id for chunk in chunks] == [1]
    assert [source.chunk_id for source in sources] == [1]
    assert chunks[0].text == 'Canonical text 1'
    # Synthetic fixture: one relevant authorized chunk, vector misses it.
    assert len(chunks[:1]) == 1  # Precision@1, Recall@1 and reciprocal rank are 1.


def test_exact_identifier_requires_owned_evidence(authorized_client, monkeypatch):
    c = authorized_client; add_documents(c.test_factory)
    vector = MagicMock(); vector.search.return_value = ([], [])
    embed = MagicMock(); embed.embed.return_value = [np.zeros(384)]
    rerank_call = MagicMock()
    monkeypatch.setattr('app.services.search_service.rerank', rerank_call)
    with c.test_factory() as db:
        chunks, sources, _ = SearchService(embed, vector).search('ERR_42', 5, db, WorkspaceAccess(1,1))
    assert chunks == [] and sources == []
    rerank_call.assert_not_called()


def test_real_qdrant_filters_and_scoped_delete(tmp_path, monkeypatch):
    client = QdrantClient(path=str(tmp_path / 'qdrant'))
    monkeypatch.setattr('app.services.vector_service.get_qdrant_client', lambda: client)
    service = VectorService(384)
    vec = [1.0] + [0.0]*383
    try:
        service.add([vec,vec], [{'chunk_id':1,'document_id':1,'workspace_id':1,'owner_id':1},
                               {'chunk_id':2,'document_id':2,'workspace_id':2,'owner_id':2}])
        client.upsert('documents', [PointStruct(id=3, vector=vec, payload={'document_id':3,'vector_id':3})])
        client.upsert('documents', [PointStruct(id=4, vector=vec, payload={'document_id':4,'vector_id':4,'workspace_id':1})])
        assert service.search(np.array(vec), 10, 1)[0] == [1]
        assert service.get_metadata([2,3,4],1) == []
        service.delete_by_document(2,1)
        assert service.search(np.array(vec),10,2)[0] == [2]
        service.delete_by_document(1,1)
        assert service.search(np.array(vec),10,1)[0] == []
        with pytest.raises(ValueError): service.add([vec],[{'chunk_id':4}])
    finally:
        client.close()


def test_legacy_migration_preserves_rows_and_is_idempotent(tmp_path):
    target = create_engine('sqlite:///' + str(tmp_path / 'legacy.db'))
    with target.begin() as c:
        c.execute(text('''CREATE TABLE documents (id INTEGER PRIMARY KEY, original_filename VARCHAR(512) NOT NULL,
            stored_filename VARCHAR(512) UNIQUE NOT NULL, content_type VARCHAR(128) NOT NULL, file_size INTEGER NOT NULL,
            status VARCHAR(10) NOT NULL, extracted_text_length INTEGER NOT NULL, used_ocr BOOLEAN NOT NULL,
            error_message TEXT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP, completed_at DATETIME)'''))
        c.execute(text("INSERT INTO documents (id, original_filename, stored_filename, content_type, file_size, status, extracted_text_length, used_ocr) VALUES (7, 'original.txt', 'original.txt', 'text/plain', 10, 'COMPLETED', 10, 0)"))
        c.execute(text('''CREATE TABLE chunks (id INTEGER PRIMARY KEY, document_id INTEGER REFERENCES documents(id),
            chunk_text TEXT NOT NULL, chunk_position INTEGER NOT NULL, token_count INTEGER NOT NULL, vector_id INTEGER UNIQUE)'''))
        c.execute(text("INSERT INTO chunks VALUES (8, 7, 'Preserved legacy content', 1, 3, 8)"))
        c.execute(text('''CREATE TABLE search_events (id INTEGER PRIMARY KEY, query TEXT NOT NULL, top_k INTEGER NOT NULL,
            result_count INTEGER NOT NULL, latency_ms FLOAT NOT NULL, average_similarity FLOAT, created_at DATETIME DEFAULT CURRENT_TIMESTAMP)'''))
        c.execute(text("INSERT INTO search_events (id, query, top_k, result_count, latency_ms) VALUES (9, 'legacy query', 1, 1, 50)"))
    with pytest.raises(RuntimeError): require_current_schema(target)
    upgrade(target); upgrade(target); require_current_schema(target)
    with target.connect() as c:
        assert c.execute(text('SELECT id, original_filename, workspace_id, owner_id FROM documents')).one() == (7,'original.txt',None,None)
        assert c.execute(text('SELECT id, query, workspace_id, owner_id FROM search_events')).one() == (9,'legacy query',None,None)
        assert c.execute(text('SELECT COUNT(*) FROM users')).scalar() == 0
        assert c.execute(text('SELECT MAX(version) FROM rag_schema_version')).scalar() == 2
        assert c.execute(text('SELECT * FROM chunks')).one() == (8,7,'Preserved legacy content',1,3,8)
    target.dispose()


def test_ingest_assigns_ownership(authorized_client, monkeypatch):
    c = authorized_client
    from app.services.ocr_service import OCRService
    from app.services.chunking_service import ChunkingService
    embedding = MagicMock(); embedding.embed.side_effect = lambda texts: [np.zeros(384) for _ in texts]
    vector = MagicMock(); vector.add.side_effect = lambda vectors, metadata: [m['chunk_id'] for m in metadata]
    vector.get_metadata.side_effect = lambda ids, workspace: [dict(m, vector_id=m['chunk_id']) for m in vector.add.call_args.args[1]]
    service = DocumentService(OCRService(), ChunkingService(), embedding, vector)
    monkeypatch.setattr('app.routes.documents._build_document_service', lambda: service)
    response = c.post('/api/documents/upload', files={'file':('owned.txt',b'Owned sample document for secure retrieval.','text/plain')})
    assert response.status_code == 202
    c.run_queued_job()
    with c.test_factory() as db:
        doc = db.get(Document,response.json()['document_id'])
        assert (doc.workspace_id,doc.owner_id,doc.status) == (1,1,IngestionStatus.COMPLETED)
    metadata = vector.add.call_args.args[1]
    assert all(m['workspace_id'] == 1 and m['owner_id'] == 1 for m in metadata)


def test_api_search_only_passes_authorized_text_to_llm(authorized_client, monkeypatch, tmp_path):
    c = authorized_client; add_documents(c.test_factory)
    qdrant = QdrantClient(path=str(tmp_path / 'end-to-end-vectors'))
    monkeypatch.setattr('app.services.vector_service.get_qdrant_client', lambda: qdrant)
    vector = VectorService(384)
    vec = np.array([1.0] + [0.0]*383)
    vector.add([vec,vec], [{'chunk_id':1,'document_id':1,'workspace_id':1,'owner_id':1},
                          {'chunk_id':2,'document_id':2,'workspace_id':2,'owner_id':2}])
    embedding = MagicMock(dimension=384); embedding.embed.return_value = [vec]
    monkeypatch.setattr('app.routes.search.EmbeddingService', lambda: embedding)
    reranker = MagicMock(); reranker.predict.return_value = [0.8]
    monkeypatch.setattr('app.services.search_service.rerank', lambda pairs: reranker.predict(pairs))
    rag = MagicMock(); rag.generate.return_value = ('Grounded test answer', [])
    monkeypatch.setattr('app.routes.search.RAGService', lambda: rag)
    try:
        response = c.post('/api/search', json={'query':'Canonical'})
        assert response.status_code == 200
        assert [chunk['document_id'] for chunk in response.json()['retrieved_chunks']] == [1]
        assert [chunk.text for chunk in rag.generate.call_args.args[1]] == ['Canonical text 1']
        claims_b = c.test_claims | {'sub':'B'}
        token_b = jwt.encode(claims_b, c.test_key, algorithm='RS256', headers={'kid':'test-key'})
        response_b = c.post('/api/search', json={'query':'Canonical'}, headers={'Authorization':'Bearer '+token_b,'X-Workspace-ID':'2'})
        assert response_b.status_code == 200
        assert [chunk['document_id'] for chunk in response_b.json()['retrieved_chunks']] == [2]
        assert c.get('/api/analytics').json()['total_searches'] == 1
    finally:
        qdrant.close()


def test_api_rejects_foreign_citation_and_canonicalizes_source(authorized_client, monkeypatch):
    from app.schemas import RetrievedChunk, SourceCitation
    chunk = RetrievedChunk(document_id=1, document_name='owned.txt', chunk_id=1,
                           chunk_position=1, similarity_score=0.9, keyword_score=0,
                           text='Owned evidence')
    service = MagicMock()
    service.search.return_value = ([chunk], [], 1.0)
    monkeypatch.setattr('app.routes.search.EmbeddingService', lambda: MagicMock(dimension=384))
    monkeypatch.setattr('app.routes.search.VectorService', lambda dimension: MagicMock())
    monkeypatch.setattr('app.routes.search.SearchService', lambda embedding, vector: service)
    rag = MagicMock()
    monkeypatch.setattr('app.routes.search.RAGService', lambda: rag)
    rag.generate.return_value = ('Foreign claim [S1]', [SourceCitation(
        document_id=2, document_name='foreign.txt', chunk_id=2, chunk_position=1,
        similarity_score=0.9)])
    response = authorized_client.post('/api/search', json={'query': 'Owned'})
    assert response.status_code == 200
    assert response.json()['sources'] == []
    assert 'sufficient' in response.json()['answer']
    rag.generate.return_value = ('Owned claim [S1]', [SourceCitation(
        document_id=1, document_name='forged-name.txt', chunk_id=1, chunk_position=99,
        similarity_score=0.9, page_number=99)])
    response = authorized_client.post('/api/search', json={'query': 'Owned'})
    assert response.status_code == 200
    assert response.json()['sources'][0]['document_name'] == 'owned.txt'
    assert response.json()['sources'][0]['page_number'] is None


def test_revoked_membership_denies_service_access(authorized_client):
    from app.models.identity import Membership
    from app.services.analytics_service import AnalyticsService
    with authorized_client.test_factory() as db:
        db.query(Membership).filter_by(user_id=1,workspace_id=1).delete(); db.commit()
        with pytest.raises(HTTPException) as denied:
            AnalyticsService.get_analytics(db,WorkspaceAccess(1,1))
        assert denied.value.status_code == 403
    assert authorized_client.get('/api/documents').status_code == 403


def test_jwks_url_is_trusted_configuration_not_token_header(authorized_client, monkeypatch):
    import httpx
    c = authorized_client
    public = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(c.test_key.public_key()))
    public.update(kid='test-key', alg='RS256', use='sig')
    seen = []
    def respond(request):
        seen.append(str(request.url))
        return httpx.Response(200, json={'keys':[public]})
    real_client = httpx.Client
    monkeypatch.setattr('app.auth.httpx.Client', lambda **kwargs: real_client(transport=httpx.MockTransport(respond), **kwargs))
    verifier = TokenVerifier(c.test_claims['iss'], 'test-client', {'rag/access'})
    token = jwt.encode(c.test_claims, c.test_key, algorithm='RS256', headers={'kid':'test-key','jku':'https://attacker.invalid/keys'})
    assert verifier.verify(token)['sub'] == 'A'
    assert seen == [c.test_claims['iss']+'/.well-known/jwks.json']
