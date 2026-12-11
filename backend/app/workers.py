"""Bounded persistent model workers; kill the process tree on timeout, never detach work."""
import atexit
from contextlib import contextmanager
from contextvars import ContextVar
import multiprocessing as mp
import os
import signal
import subprocess
import time
import tempfile
from threading import Lock

from app.config import get_settings
from app.protection import ResourceError

active_worker = ContextVar('active_worker', default=None)
isolated_process = False


def _serve(connection, configuration, scratch):
    global isolated_process
    isolated_process = True
    if os.name != 'nt':
        os.setsid()
    # Third-party libraries must not print document/provider information.
    import sys
    sys.stdout = open(os.devnull, 'w')
    sys.stderr = open(os.devnull, 'w')
    tempfile.tempdir = scratch
    os.environ['TMPDIR'] = os.environ['TEMP'] = os.environ['TMP'] = scratch
    from app import config
    snapshot = config.Settings(_env_file=None, **configuration)
    config.get_settings = lambda: snapshot
    connection.send(('ready', None))
    while True:
        try:
            operation, args = connection.recv()
        except EOFError:
            return
        try:
            if operation == 'extract':
                if os.name == 'posix':
                    import resource
                    # Parser-only worker: cap virtual address space before loading
                    # PDF, DOCX or OCR libraries. Descendant tools inherit the cap.
                    limit = snapshot.parser_address_space_mb * 1024 * 1024
                    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
                from app.services.ocr_service import OCRService
                result = OCRService().extract(*args)
            elif operation == 'embed':
                from app.services.embedding_service import EmbeddingService
                result = EmbeddingService().embed(*args)
            elif operation == 'rerank':
                from app.services.model_cache import rerank
                result = rerank(*args)
            elif operation == 'llm':
                from app.services.rag_service import RAGService
                result = RAGService()._call_llm(*args)
            else:
                raise ValueError('Unknown worker operation')
            connection.send(('ok', result))
        except ResourceError as exc:
            connection.send(('error', (exc.code, exc.message, exc.status)))
        except Exception:
            connection.send(('error', ('processing_failed', 'Document or model processing failed.', 422)))


class Worker:
    def __init__(self):
        self.process = None
        self.connection = None
        self.group_ready = False
        self.scratch = None
        self.job = None

    def stop(self):
        process = self.process
        if process is not None:
            if self.job is not None:
                self.job.close()
                self.job = None
                process.join(5)
            if os.name != 'nt' and self.group_ready:
                try: os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError: pass
            if process.is_alive():
                if os.name == 'nt':
                    subprocess.run(['taskkill', '/PID', str(process.pid), '/T', '/F'], stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, timeout=10, check=False)
                elif self.group_ready:
                    try: os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError: pass
                else:
                    process.kill()
                process.join(5)
                if process.is_alive():
                    # Keep the lease occupied rather than allowing more work to accumulate.
                    raise RuntimeError('Unable to terminate worker')
            process.close()
        if self.connection is not None:
            self.connection.close()
        self.process, self.connection, self.group_ready = None, None, False
        if self.scratch is not None:
            self.scratch.cleanup()
            self.scratch = None

    def call(self, operation, args, timeout):
        deadline = time.monotonic() + timeout
        try:
            if operation == 'extract' and self.process is not None:
                # Do not parse inside a model-warmed process with unknown VA size.
                self.stop()
            if self.process is None:
                context = mp.get_context('spawn')
                self.connection, child = context.Pipe()
                self.scratch = tempfile.TemporaryDirectory(prefix='rag-worker-')
                self.process = context.Process(target=_serve, args=(child, get_settings().model_dump(), self.scratch.name), daemon=False)
                self.process.start()
                child.close()
                if not self.connection.poll(max(0, deadline-time.monotonic())):
                    raise TimeoutError()
                if self.connection.recv()[0] != 'ready':
                    raise RuntimeError('Worker startup failed')
                self.group_ready = True
                if os.name == 'nt':
                    from app.windows_job import WindowsJob
                    try:
                        self.job = WindowsJob(self.process.pid)
                    except Exception:
                        self.stop()
                        raise ResourceError('worker_unavailable', 'Secure processing workers are unavailable.', 503) from None
            self.connection.send((operation, args))
            if not self.connection.poll(max(0, deadline-time.monotonic())):
                raise TimeoutError()
            kind, value = self.connection.recv()
            if kind == 'error':
                raise ResourceError(*value)
            return value
        except (TimeoutError, EOFError, BrokenPipeError):
            self.stop()
            raise ResourceError('processing_timeout', 'Processing timed out. Try a smaller document or request.', 504) from None
        finally:
            if operation == 'extract' and self.process is not None:
                self.stop()


class WorkerPool:
    def __init__(self):
        self.lock = Lock()
        self.workers = []
        self.busy = set()

    @contextmanager
    def lease(self, seconds):
        with self.lock:
            available = next((w for w in self.workers if w not in self.busy), None)
            if available is None:
                s = get_settings()
                if len(self.workers) >= s.max_concurrent_ingestions + s.max_concurrent_searches:
                    raise ResourceError('busy', 'The backend is busy. Please retry shortly.', 429, 5)
                available = Worker()
                self.workers.append(available)
            self.busy.add(available)
        deadline = time.monotonic() + seconds
        token = active_worker.set((available, deadline))
        safe_to_release = True
        try:
            yield
        except BaseException:
            try:
                available.stop()
            except Exception:
                safe_to_release = False
                raise
            raise
        finally:
            active_worker.reset(token)
            if safe_to_release:
                with self.lock:
                    self.busy.discard(available)

    def close(self):
        for worker in self.workers:
            worker.stop()


pool = WorkerPool()
atexit.register(pool.close)


def check_deadline():
    current = active_worker.get()
    if current and time.monotonic() >= current[1]:
        raise ResourceError('processing_timeout', 'Processing time limit exceeded.', 504)


def remote(operation, *args, timeout=None):
    worker, deadline = active_worker.get()
    remaining = deadline - time.monotonic()
    if timeout is not None:
        remaining = min(remaining, timeout)
    if remaining <= 0:
        raise ResourceError('processing_timeout', 'Processing time limit exceeded.', 504)
    return worker.call(operation, args, remaining)
