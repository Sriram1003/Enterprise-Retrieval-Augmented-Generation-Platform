import asyncio
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import threading
import time
from types import SimpleNamespace
from unittest.mock import MagicMock
import zipfile

import numpy as np
import pytest
from pypdf import PdfWriter
from docx import Document as WordDocument
from fastapi.testclient import TestClient

from app.auth import WorkspaceAccess
from app.config import get_settings
from app.models import Document, IngestionStatus
from app.protection import ResourceError, RateBudget, Admission
from app.request_guard import RequestGuard
from app.services.file_validation import filename_type, validate_file
from app.services.ocr_service import OCRService
from app.services.document_service import DocumentService
from app.services.chunking_service import ChunkingService
from app.services.rag_service import RAGService
from app.workers import Worker, WorkerPool


async def invoke_guard(parts, headers=(), path='/api/documents/upload', app=None):
    messages = []
    received = iter(parts)
    async def receive():
        part = next(received)
        return {'type':'http.request','body':part[0],'more_body':part[1]}
    async def send(message): messages.append(message)
    async def ok(scope, receive, send):
        await send({'type':'http.response.start','status':200,'headers':[]})
        await send({'type':'http.response.body','body':b'ok'})
    scope = {'type':'http','method':'POST','path':path,'headers':list(headers),'client':('127.0.0.1',1)}
    # Isolate raw ASGI body/admission behavior; full API tests exercise real signed JWT validation.
    class BodyTestGuard(RequestGuard):
        async def authenticate_workload(self, scope): return {'iss':'test','sub':'body-test'}
    await BodyTestGuard(app or ok)(scope,receive,send)
    return messages


@pytest.mark.parametrize('headers,parts,status', [
    ([], [(b'a'*600000,True),(b'b'*600000,False)],413),
    ([(b'content-length',b'1')],[(b'a'*600000,True),(b'b'*600000,False)],413),
    ([(b'content-length',b'1')],[(b'abc',False)],400),
    ([(b'content-length',b'4')],[(b'abc',False)],400),
    ([(b'content-length',b'99999999')],[],413),
    ([(b'content-length',b'-1')],[],400),
    ([(b'content-length',b'1'),(b'content-length',b'2')],[],400),
])
def test_stream_limits_before_parser(monkeypatch, headers, parts, status):
    monkeypatch.setattr(get_settings(),'max_upload_size_mb',1)
    called = []
    async def parser(*args): called.append(True)
    messages = asyncio.run(invoke_guard(parts,headers,app=parser))
    assert messages[0]['status'] == status
    assert not called
    assert b'x-request-id' in dict(messages[0]['headers'])


def test_spooled_request_is_closed_on_rejection(monkeypatch):
    import tempfile
    files = []; original = tempfile.TemporaryFile
    def track():
        f = original(); files.append(f); return f
    monkeypatch.setattr('app.request_guard.tempfile.TemporaryFile',track)
    monkeypatch.setattr(get_settings(),'max_upload_size_mb',1)
    asyncio.run(invoke_guard([(b'a'*1200000,False)]))
    assert files and all(f.closed for f in files)


@pytest.mark.parametrize('name', ['../x.pdf','x\\y.txt','a:b.txt','CON.txt','x\x00.txt','x'*181+'.txt'])
def test_unsafe_filename(name):
    with pytest.raises(ResourceError): filename_type(name)


@pytest.mark.parametrize('name,content', [('x.pdf',b'not a pdf'),('x.docx',b'not zip'),
    ('x.txt',b'\x00\xff'),('x.txt',b'%PDF-1.7 fake'),('x.pdf',b'%PDF-1.7\nmalformed'),
    ('x.docx',b'PK\x03\x04broken')])
def test_invalid_documents(tmp_path,name,content):
    path = tmp_path/name; path.write_bytes(content)
    with pytest.raises(ResourceError): OCRService().extract(path,'application/octet-stream')


@pytest.mark.parametrize('mode', ['ratio','size','entries','xml','traversal'])
def test_docx_archive_limits(tmp_path,monkeypatch,mode):
    path = tmp_path/'archive.docx'
    document = WordDocument(); document.add_paragraph('Good content'); document.save(path)
    with zipfile.ZipFile(path,'a',compression=zipfile.ZIP_DEFLATED) as archive:
        if mode == 'ratio': archive.writestr('bomb.bin',b'a'*200000)
        if mode == 'size':
            monkeypatch.setattr(get_settings(),'max_docx_expanded_mb',1)
            archive.writestr('large.bin',os.urandom(1100000))
        if mode == 'entries': monkeypatch.setattr(get_settings(),'max_docx_entries',2)
        if mode == 'xml': archive.writestr('evil.xml','<!DOCTYPE a [<!ENTITY x "secret">]><a>&x;</a>')
        if mode == 'traversal': archive.writestr('../escape.txt','bad')
    with pytest.raises(ResourceError): validate_file(path)


def test_valid_docx_regression(tmp_path):
    path = tmp_path/'good.docx'; document=WordDocument(); document.add_paragraph('Good text'); document.save(path)
    assert OCRService().extract(path,'application/octet-stream') == ([(1,'Good text')],False)


def test_pdf_page_and_ocr_limits(tmp_path,monkeypatch):
    path = tmp_path/'pages.pdf'; writer=PdfWriter()
    for _ in range(3): writer.add_blank_page(width=612,height=792)
    writer.write(path)
    monkeypatch.setattr(get_settings(),'max_pdf_pages',2)
    with pytest.raises(ResourceError,match='PDF page limit'): OCRService().extract(path,'application/pdf')
    monkeypatch.setattr(get_settings(),'max_pdf_pages',100)
    monkeypatch.setattr(get_settings(),'max_ocr_pages',2)
    monkeypatch.setattr(OCRService,'_ocr_page',lambda *args:'OCR sample')
    with pytest.raises(ResourceError,match='OCR page limit'): OCRService().extract(path,'application/pdf')


def test_ocr_one_page_timeout_and_temp_cleanup(tmp_path,monkeypatch):
    from PIL import Image
    captured = []
    def render(path, **kwargs):
        captured.append(kwargs)
        output = Path(kwargs['output_folder'])/'page.png'; Image.new('RGB',(50,50)).save(output)
        return [str(output)]
    def timeout(image, **kwargs):
        assert 0 < kwargs['timeout'] <= 30
        raise RuntimeError('Tesseract process timeout')
    monkeypatch.setattr('pdf2image.convert_from_path',render)
    monkeypatch.setattr('pytesseract.image_to_string',timeout)
    with pytest.raises(ResourceError,match='OCR failed'): OCRService()._ocr_page(tmp_path/'x.pdf',5)
    assert captured[0]['first_page'] == captured[0]['last_page'] == 5
    assert captured[0]['paths_only'] is True and captured[0]['thread_count'] == 1
    assert not Path(captured[0]['output_folder']).exists()


def _stalled_worker(connection, configuration, scratch):
    if os.name != 'nt': os.setsid()
    connection.send(('ready',None))
    connection.recv()  # Parent installs Windows job containment before allowing work.
    child = subprocess.Popen([sys.executable,'-c','import time; time.sleep(120)'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    Path(scratch,'partial.tmp').write_text('temporary')
    connection.send(('ok',child.pid))
    connection.recv(); time.sleep(120)


def process_alive(pid):
    if os.name == 'nt':
        import ctypes
        kernel = ctypes.WinDLL('kernel32',use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        kernel.GetExitCodeProcess.argtypes = [ctypes.c_void_p,ctypes.POINTER(ctypes.c_ulong)]
        kernel.CloseHandle.argtypes = [ctypes.c_void_p]
        handle = kernel.OpenProcess(0x1000,False,pid)
        if not handle: return False
        code=ctypes.c_ulong(); kernel.GetExitCodeProcess(handle,ctypes.byref(code)); kernel.CloseHandle(handle)
        return code.value == 259
    try:
        os.kill(pid,0)
        status=Path(f'/proc/{pid}/stat')
        return not (status.exists() and status.read_text().split()[2] == 'Z')
    except ProcessLookupError: return False


def test_timeout_kills_real_process_tree_and_cleans_scratch(monkeypatch):
    monkeypatch.setattr('app.workers._serve',_stalled_worker)
    worker=Worker()
    try:
        child_pid=worker.call('warm',(),30)
        parent_pid=worker.process.pid; scratch=Path(worker.scratch.name)
        assert scratch.exists() and process_alive(child_pid)
        with pytest.raises(ResourceError) as error: worker.call('hang',(),0.15)
        assert error.value.status == 504
        assert not process_alive(parent_pid) and not process_alive(child_pid)
        assert not scratch.exists()
    finally:
        worker.stop()


def test_real_parser_worker_is_ephemeral(tmp_path):
    path=tmp_path/'ok.txt'; path.write_text('Valid worker text')
    worker=Worker()
    try:
        assert worker.call('extract',(path,'text/plain'),30) == ([(1,'Valid worker text')],False)
        assert worker.process is None
        assert worker.call('extract',(path,'text/plain'),30)[0][0][1] == 'Valid worker text'
        assert worker.process is None
    finally: worker.stop()


def make_service(ocr=None):
    embedding=MagicMock(); embedding.embed.side_effect=lambda texts:[np.zeros(384) for _ in texts]
    vector=MagicMock(); vector.add.side_effect=lambda vectors,meta:[m['chunk_id'] for m in meta]
    vector.get_metadata.side_effect=lambda ids,workspace:[dict(m,vector_id=m['chunk_id']) for m in vector.add.call_args.args[1]]
    return DocumentService(ocr or OCRService(),ChunkingService(),embedding,vector)


def test_failed_upload_cleanup_and_redaction(authorized_client,monkeypatch,caplog):
    c=authorized_client; service=make_service(MagicMock())
    monkeypatch.setattr(get_settings(),'max_ingestion_attempts',1)
    service._ocr.extract.side_effect=RuntimeError('Bearer SECRET_JWT private document API_KEY=secret')
    monkeypatch.setattr('app.routes.documents._build_document_service',lambda:service)
    response=c.post('/api/documents/upload',files={'file':('failed.txt',b'content','text/plain')})
    assert response.status_code == 202
    c.run_queued_job()
    status = c.get(f"/api/documents/jobs/{response.json()['id']}")
    assert status.json()['state'] == 'failed'
    assert 'SECRET_JWT' not in response.text+caplog.text and 'private document' not in caplog.text
    assert len(list(get_settings().upload_dir.iterdir())) == 1  # reservation retained until explicit deletion
    with c.test_factory() as db:
        row=db.query(Document).one()
        assert row.status == IngestionStatus.FAILED and row.file_size == len(b'content')
        assert row.error_message == 'Document processing did not complete.'
    assert 'processing_failed' in caplog.text


def test_workspace_document_and_storage_quota(authorized_client,monkeypatch):
    c=authorized_client; service=make_service()
    monkeypatch.setattr('app.routes.documents._build_document_service',lambda:service)
    monkeypatch.setattr(get_settings(),'max_workspace_documents',1)
    assert c.post('/api/documents/upload',files={'file':('first.txt',b'First text','text/plain')}).status_code == 202
    assert c.post('/api/documents/upload',files={'file':('second.txt',b'Another','text/plain')}).status_code == 409
    monkeypatch.setattr(get_settings(),'max_workspace_documents',50)
    monkeypatch.setattr(get_settings(),'max_workspace_storage_mb',1)
    assert c.post('/api/documents/upload',files={'file':('large.txt',b'a'*1048576,'text/plain')}).status_code == 409


def test_concurrent_quota_cannot_overbook(authorized_client,monkeypatch):
    c=authorized_client; entered=threading.Event(); release=threading.Event()
    ocr=MagicMock()
    def extract(*args): entered.set(); assert release.wait(10); return [(1,'safe text')],False
    ocr.extract.side_effect=extract; service=make_service(ocr)
    monkeypatch.setattr(get_settings(),'max_workspace_documents',1)
    def ingest():
        with c.test_factory() as db: return service.ingest(b'data','x.txt','text/plain',db,WorkspaceAccess(1,1))
    with ThreadPoolExecutor(max_workers=2) as executor:
        first=executor.submit(ingest)
        try:
            assert entered.wait(5)
            second=executor.submit(ingest)
            with pytest.raises(ResourceError,match='quota'): second.result(timeout=5)
        finally: release.set()
        assert first.result(timeout=10).document.status == 'completed'
    with c.test_factory() as db: assert db.query(Document).count() == 1


def test_per_user_limits_and_retry(authorized_client,monkeypatch):
    c=authorized_client
    monkeypatch.setattr(get_settings(),'upload_requests_per_minute',2)
    for _ in range(2): assert c.post('/api/documents/upload',files={'file':('bad.exe',b'x')}).status_code == 415
    response=c.post('/api/documents/upload',files={'file':('bad.exe',b'x')},headers={'X-User-ID':'someone-else'})
    assert response.status_code == 429 and int(response.headers['retry-after']) > 0
    assert c.get('/api/workspaces').status_code == 200


def test_rate_budgets_are_independent_and_expire(monkeypatch):
    budget=RateBudget(); now=[100.]
    monkeypatch.setattr('app.protection.time.monotonic',lambda:now[0])
    budget.check(('user',1),1); budget.check(('user',2),1)
    with pytest.raises(ResourceError): budget.check(('user',1),1)
    now[0]+=61; budget.check(('user',1),1)


@pytest.mark.parametrize('kind,limit',[('ingestion',1),('search',2)])
def test_admission_has_no_queue(kind,limit):
    from contextlib import ExitStack
    admission=Admission()
    with ExitStack() as stack:
        for _ in range(limit): stack.enter_context(admission.enter(kind,limit))
        with pytest.raises(ResourceError) as error:
            with admission.enter(kind,limit): pass
        assert error.value.status == 429 and error.value.retry
    assert admission.active[kind] == 0


@pytest.mark.parametrize('body',[{'query':'x'*2001},{'query':'x','chat_history':[{'role':'user','content':'x'}]*11},
    {'query':'x','chat_history':[{'role':'system','content':'x'}]},
    {'query':'x','chat_history':[{'role':'user','content':'x'*2001}]}])
def test_query_history_bounds(authorized_client,body):
    response=authorized_client.post('/api/search',json=body)
    assert response.status_code == 422 and 'input' not in response.text


def test_models_initialize_once_under_contention(monkeypatch):
    import sentence_transformers
    from app.services import model_cache
    model_cache._embeddings.clear(); model_cache._rerankers.clear()
    embedding=MagicMock(); embedding.encode.return_value=np.zeros((1,384))
    factory=MagicMock(return_value=embedding)
    monkeypatch.setattr(sentence_transformers,'SentenceTransformer',factory)
    reranker=MagicMock(); reranker.predict.return_value=[1.0]
    rerank_factory=MagicMock(return_value=reranker)
    monkeypatch.setattr(sentence_transformers,'CrossEncoder',rerank_factory)
    try:
        with ThreadPoolExecutor(max_workers=4) as executor:
            list(executor.map(lambda _:model_cache.encode('BAAI/bge-small-en-v1.5',['x']),range(8)))
            list(executor.map(lambda _:model_cache.rerank([['q','x']]),range(8)))
        factory.assert_called_once_with('BAAI/bge-small-en-v1.5')
        rerank_factory.assert_called_once_with('cross-encoder/ms-marco-MiniLM-L-6-v2')
    finally: model_cache._embeddings.clear(); model_cache._rerankers.clear()


def test_provider_timeout_and_output_controls(monkeypatch):
    import ollama
    client=MagicMock(); client.chat.return_value={'message':{'content':'answer'}}
    factory=MagicMock(return_value=client); monkeypatch.setattr(ollama,'Client',factory)
    rag=RAGService(); assert rag._call_ollama('prompt') == 'answer'
    assert factory.call_args.kwargs['timeout'] == 60
    assert client.chat.call_args.kwargs['options']['num_predict'] == 1024
    client.chat.side_effect=TimeoutError('secret')
    with pytest.raises(ResourceError) as error: rag._call_ollama('prompt')
    assert error.value.status == 504 and 'secret' not in error.value.message


def test_context_budget(authorized_client,monkeypatch):
    monkeypatch.setattr(get_settings(),'max_context_chars',4000)
    rag=RAGService(); call=MagicMock(); monkeypatch.setattr(rag,'_call_llm',call)
    with pytest.raises(ResourceError,match='context budget'):
        rag.generate('q',[],[{'role':'user','content':'x'*4000}])
    call.assert_not_called()


def test_pagination_bounds(authorized_client):
    assert authorized_client.get('/api/documents?limit=51').status_code == 422
    assert authorized_client.get('/api/documents?offset=-1').status_code == 422


@pytest.mark.parametrize('limit_name,limit_value',[('max_extracted_chars',5),('max_document_chunks',1)])
def test_text_and_chunk_limits_fail_without_indexing(authorized_client,monkeypatch,limit_name,limit_value):
    c=authorized_client; service=make_service()
    monkeypatch.setattr(get_settings(),limit_name,limit_value)
    monkeypatch.setattr('app.routes.documents._build_document_service',lambda:service)
    response=c.post('/api/documents/upload',files={'file':('many.txt',b'word '*1500,'text/plain')})
    assert response.status_code == 202
    c.run_queued_job()
    assert c.get(f"/api/documents/jobs/{response.json()['id']}").json()['state'] == 'failed'
    service._vector.add.assert_not_called()
    assert len(list(get_settings().upload_dir.iterdir())) == 1


def test_openai_and_gemini_controls(monkeypatch):
    import openai
    from google import genai
    client=MagicMock(); client.__enter__.return_value=client
    client.chat.completions.create.return_value=SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content='ok'))])
    factory=MagicMock(return_value=client); monkeypatch.setattr(openai,'OpenAI',factory)
    rag=RAGService(); assert rag._call_openai('prompt') == 'ok'
    assert factory.call_args.kwargs['max_retries'] == 0 and factory.call_args.kwargs['timeout'] == 60
    assert client.chat.completions.create.call_args.kwargs['max_tokens'] == 1024
    model=MagicMock(); model.models.generate_content.return_value=SimpleNamespace(text='ok')
    model.__enter__.return_value=model
    gemini_factory=MagicMock(return_value=model)
    monkeypatch.setattr(genai,'Client',gemini_factory)
    assert rag._call_gemini('prompt') == 'ok'
    kwargs=model.models.generate_content.call_args.kwargs
    assert kwargs['config'].max_output_tokens == 1024
    assert kwargs['model'] == rag._model
    options=gemini_factory.call_args.kwargs['http_options']
    assert options.timeout == 60000 and options.retry_options.attempts == 1
    model.models.generate_content.side_effect=RuntimeError('SECRET_PROVIDER_CREDENTIAL')
    with pytest.raises(ResourceError) as error: rag._call_gemini('prompt')
    assert error.value.status == 502 and 'SECRET' not in str(error.value)


def test_search_provider_error_is_not_a_success_answer(authorized_client,monkeypatch):
    from app.schemas import RetrievedChunk
    service=MagicMock(); service.search.return_value=([RetrievedChunk(document_id=1,document_name='x',chunk_id=1,
        chunk_position=1,similarity_score=1.0,text='allowed',keyword_score=0.0)],[],1.0)
    monkeypatch.setattr('app.routes.search.SearchService',lambda *args:service)
    monkeypatch.setattr('app.routes.search.VectorService',MagicMock())
    rag=MagicMock(); rag.generate.side_effect=ResourceError('upstream_timeout','The answer provider timed out.',504)
    monkeypatch.setattr('app.routes.search.RAGService',lambda:rag)
    response=authorized_client.post('/api/search',json={'query':'q'})
    assert response.status_code == 504 and 'answer' not in response.json()
    assert response.json()['code'] == 'upstream_timeout'


@pytest.mark.parametrize('path,limit',[('/api/documents/upload',1),('/api/search',2)])
def test_http_concurrent_work_is_rejected(path,limit):
    async def scenario():
        started=asyncio.Event(); release=asyncio.Event(); count=0
        async def held(scope,receive,send):
            nonlocal count
            count+=1
            if count == limit: started.set()
            await release.wait()
            await send({'type':'http.response.start','status':200,'headers':[]})
            await send({'type':'http.response.body','body':b'ok'})
        tasks=[asyncio.create_task(invoke_guard([(b'',False)],path=path,app=held)) for _ in range(limit)]
        try:
            await asyncio.wait_for(started.wait(),5)
            rejected=await invoke_guard([(b'',False)],path=path,app=held)
            assert rejected[0]['status'] == 429
            assert dict(rejected[0]['headers'])[b'retry-after'] == b'5'
        finally:
            release.set(); await asyncio.gather(*tasks)
    asyncio.run(scenario())


def test_forwarded_headers_do_not_change_ip_budget(monkeypatch):
    monkeypatch.setattr(get_settings(),'ip_requests_per_minute',1)
    assert asyncio.run(invoke_guard([(b'',False)],headers=[(b'x-forwarded-for',b'1.1.1.1')]))[0]['status'] == 200
    assert asyncio.run(invoke_guard([(b'',False)],headers=[(b'x-forwarded-for',b'2.2.2.2')]))[0]['status'] == 429


def test_multipart_rejects_multiple_files_and_fields(authorized_client):
    c=authorized_client
    response=c.post('/api/documents/upload',files=[('file',('a.txt',b'a')),('extra',('b.txt',b'b'))])
    assert response.status_code == 400
    response=c.post('/api/documents/upload',files={'file':('a.txt',b'a')},data={'unneeded':'field'})
    assert response.status_code == 400
    assert not list(get_settings().upload_dir.iterdir())


def test_ocr_watchdog_covers_entire_page_and_is_cancelled(monkeypatch,tmp_path):
    timer=MagicMock(); factory=MagicMock(return_value=timer)
    monkeypatch.setattr('app.workers.isolated_process',True)
    monkeypatch.setattr('app.services.ocr_service.Timer',factory)
    monkeypatch.setattr(OCRService,'_render_and_read',lambda *args:'read text')
    assert OCRService()._ocr_page(tmp_path/'x.pdf',1) == 'read text'
    assert factory.call_args.args[0] == 30
    timer.start.assert_called_once(); timer.cancel.assert_called_once()


def test_unreadable_ocr_page_is_not_silently_skipped(tmp_path,monkeypatch):
    path=tmp_path/'blank.pdf'; writer=PdfWriter(); writer.add_blank_page(width=612,height=792); writer.write(path)
    monkeypatch.setattr(OCRService,'_ocr_page',lambda *args:'')
    with pytest.raises(ResourceError,match='not indexed'): OCRService().extract(path,'application/pdf')
