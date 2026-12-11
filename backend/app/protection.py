"""Single-process admission, bounded rate state, safe operational errors."""
from collections import OrderedDict, deque
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock, RLock
import json
import logging
import math
import time

request_id = ContextVar('request_id', default='internal')
logger = logging.getLogger('rag.security')


class ResourceError(Exception):
    def __init__(self, code, message, status=422, retry=None):
        self.code, self.message, self.status, self.retry = code, message, status, retry
        super().__init__(message)


def log_failure(code, exc):
    # Allowlisted fields only: no exception text, traceback, headers, paths or content.
    logger.error(json.dumps({'event': 'request_failed', 'request_id': request_id.get(),
                             'code': code, 'exception_type': type(exc).__name__}))


class RateBudget:
    def __init__(self):
        self.lock = Lock()
        self.windows = OrderedDict()

    def check(self, key, limit):
        now = time.monotonic()
        with self.lock:
            # Bounded memory without evicting active rate windows (fail closed when full).
            while self.windows:
                oldest, values = next(iter(self.windows.items()))
                if values and now - values[-1] < 60:
                    break
                self.windows.pop(oldest)
            if key not in self.windows and len(self.windows) >= 10000:
                raise ResourceError('rate_capacity', 'Request capacity reached. Try again shortly.', 429, 60)
            values = self.windows.setdefault(key, deque())
            while values and now - values[0] >= 60:
                values.popleft()
            if len(values) >= limit:
                raise ResourceError('rate_limit', 'Too many requests. Please wait before retrying.', 429,
                                    max(1, math.ceil(60 - (now - values[0]))))
            values.append(now)
            self.windows.move_to_end(key)


rates = RateBudget()
quota_lock = RLock()


class Admission:
    def __init__(self):
        self.lock = Lock()
        self.active = {'ingestion': 0, 'search': 0}

    @contextmanager
    def enter(self, kind, limit):
        with self.lock:
            if self.active[kind] >= limit:
                raise ResourceError('busy', 'The backend is busy. Please retry shortly.', 429, 5)
            self.active[kind] += 1
        try:
            yield
        finally:
            with self.lock:
                self.active[kind] -= 1


admission = Admission()


def user_budget(user_id, request):
    from app.config import get_settings
    s = get_settings()
    path, method = request.url.path, request.method
    if path.endswith('/upload'):
        category, limit = 'upload', s.upload_requests_per_minute
    elif path == '/api/search':
        category, limit = 'search', s.search_requests_per_minute
    elif method == 'DELETE':
        category, limit = 'delete', s.delete_requests_per_minute
    elif path == '/api/workspaces' and method == 'POST':
        category, limit = 'workspace', s.workspace_requests_per_minute
    else:
        category, limit = 'read', s.read_requests_per_minute
    rates.check(('user', user_id, category), limit)
