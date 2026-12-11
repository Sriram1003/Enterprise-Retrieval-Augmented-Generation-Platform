"""ASGI guard runs before Starlette's multipart/JSON parser."""
import asyncio
from contextlib import nullcontext
import tempfile
import uuid
from starlette.responses import JSONResponse
from starlette.concurrency import run_in_threadpool
from fastapi import HTTPException
from app.config import get_settings
from app.protection import ResourceError, admission, rates, request_id, log_failure


class RequestGuard:
    def __init__(self, app):
        self.app = app

    async def authenticate_workload(self, scope):
        from app.auth import get_verifier
        headers = [v for k,v in scope.get('headers', []) if k.lower() == b'authorization']
        if len(headers) != 1 or not headers[0].lower().startswith(b'bearer '):
            raise ResourceError('authentication_required', 'Authentication required', 401)
        try:
            token = headers[0][7:].decode('ascii')
            return await run_in_threadpool(get_verifier().verify, token)
        except HTTPException as exc:
            raise ResourceError('authentication_failed', exc.detail, exc.status_code) from None
        except UnicodeError:
            raise ResourceError('authentication_failed', 'Invalid access token', 401) from None

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        identifier = uuid.uuid4().hex
        token = request_id.set(identifier)
        scope.setdefault('state', {})['request_id'] = identifier
        started = False

        async def identified_send(message):
            nonlocal started
            if message['type'] == 'http.response.start':
                started = True
                message['headers'] = list(message.get('headers', [])) + [(b'x-request-id', identifier.encode())]
            await send(message)

        try:
            s = get_settings()
            peer = (scope.get('client') or ('unknown', 0))[0]
            rates.check(('ip', peer), s.ip_requests_per_minute)
            path = scope['path']
            upload = path == '/api/documents/upload' and scope['method'] == 'POST'
            search = path == '/api/search' and scope['method'] == 'POST'
            if upload or search:
                # Reject anonymous/forged callers before reserving a heavy-work slot or reading their body.
                claims = await self.authenticate_workload(scope)
                rates.check(('verified', claims['iss'], claims['sub'], 'upload' if upload else 'search'),
                            s.upload_requests_per_minute if upload else s.search_requests_per_minute)
            guard = admission.enter('ingestion', s.max_concurrent_ingestions) if upload else (
                admission.enter('search', s.max_concurrent_searches) if search else nullcontext())
            with guard:
                limit = s.max_upload_size_mb * 1024 * 1024 + 65536 if upload else 65536
                lengths = [v for k,v in scope.get('headers', []) if k.lower() == b'content-length']
                declared = None
                if lengths:
                    if len(lengths) != 1 or len(lengths[0]) > 20 or not lengths[0].isdigit():
                        raise ResourceError('invalid_length', 'Invalid request length.', 400)
                    declared = int(lengths[0])
                    if declared > limit:
                        raise ResourceError('body_too_large', 'Request exceeds the upload or request size limit.', 413)
                # Disk-backed, bounded replay: multipart parsing cannot start until the full body passes.
                with tempfile.TemporaryFile() as body:
                    count = 0
                    async with asyncio.timeout(s.body_timeout_seconds):
                        while True:
                            message = await receive()
                            if message['type'] == 'http.disconnect':
                                return
                            part = message.get('body', b'')
                            count += len(part)
                            if count > limit:
                                raise ResourceError('body_too_large', 'Request exceeds the upload or request size limit.', 413)
                            body.write(part)
                            if not message.get('more_body', False):
                                break
                    if declared is not None and declared != count:
                        raise ResourceError('invalid_length', 'Request length does not match the body.', 400)
                    body.seek(0)
                    async def replay():
                        data = body.read(65536)
                        return {'type': 'http.request', 'body': data, 'more_body': body.tell() < count}
                    await self.app(scope, replay, identified_send)
        except TimeoutError:
            if not started:
                await JSONResponse({'detail': 'Request body timed out.', 'code': 'body_timeout', 'request_id': identifier}, status_code=408)(scope, receive, identified_send)
        except ResourceError as exc:
            if not started:
                headers = {'Retry-After': str(exc.retry)} if exc.retry else {}
                if exc.status == 401:
                    headers['WWW-Authenticate'] = 'Bearer'
                await JSONResponse({'detail': exc.message, 'code': exc.code, 'request_id': identifier}, status_code=exc.status, headers=headers)(scope, receive, identified_send)
        except Exception as exc:
            log_failure('internal_error', exc)
            if not started:
                await JSONResponse({'detail': 'Internal server error', 'code': 'internal_error', 'request_id': identifier}, status_code=500)(scope, receive, identified_send)
        finally:
            request_id.reset(token)
