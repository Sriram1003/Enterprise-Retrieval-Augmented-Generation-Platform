"""Isolation is established before importing application modules."""
import os
import socket
import tempfile
from pathlib import Path

TEST_ROOT = tempfile.TemporaryDirectory(prefix="rag-security-tests-")
root = Path(TEST_ROOT.name)
os.environ.update({
    "DATABASE_URL": "sqlite:///" + str(root / "test.db"),
    "UPLOAD_DIR": str(root / "uploads"), "QDRANT_PATH": str(root / "vectors"),
    "QDRANT_URL": "", "QDRANT_API_KEY": "", "OPENAI_API_KEY": "",
    "GEMINI_API_KEY": "", "LLM_PROVIDER": "ollama", "SEED_SAMPLE_DOCS": "false",
    "AUTH_ISSUER": "", "AUTH_CLIENT_ID": "", "AUTH_REQUIRED_SCOPES": "",
    "HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1",
})

import pytest
from app.database import engine
from app.migrations import upgrade

upgrade(engine)


def pytest_sessionfinish(session, exitstatus):
    from app.services.vector_service import get_qdrant_client
    if get_qdrant_client.cache_info().currsize:
        get_qdrant_client().close()
        get_qdrant_client.cache_clear()
    from app.workers import pool
    pool.close()
    engine.dispose()
    TEST_ROOT.cleanup()


@pytest.fixture(autouse=True)
def no_external_network(monkeypatch):
    # Windows implements asyncio's internal socketpair with a loopback connect.
    # Permit that operation only; model/provider connections remain blocked.
    import threading
    from app.protection import rates
    rates.windows.clear()
    local = threading.local()
    real_pair = socket.socketpair
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex
    def pair(*args, **kwargs):
        local.internal_pair = True
        try:
            return real_pair(*args, **kwargs)
        finally:
            local.internal_pair = False
    def connect(sock, address):
        if getattr(local, "internal_pair", False):
            return real_connect(sock, address)
        raise AssertionError("External network is forbidden in the test suite")
    def connect_ex(sock, address):
        if getattr(local, "internal_pair", False):
            return real_connect_ex(sock, address)
        raise AssertionError("External network is forbidden in the test suite")
    monkeypatch.setattr(socket, "socketpair", pair)
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)


@pytest.fixture
def authorized_client(monkeypatch, tmp_path):
    from contextlib import nullcontext
    # Pipeline integrations below mock model inference. Worker lifecycle has separate real-process tests.
    monkeypatch.setattr("app.workers.pool.lease", lambda seconds: nullcontext())
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from app.main import app
    from app.database import get_db
    from app.auth import TokenVerifier
    from app.models.identity import User, Workspace, Membership
    from app.config import get_settings
    import jwt
    import json
    import time
    from cryptography.hazmat.primitives.asymmetric import rsa

    target = create_engine("sqlite:///" + str(tmp_path / "isolated.db"), connect_args={"check_same_thread": False})
    upgrade(target)
    factory = sessionmaker(target)
    monkeypatch.setattr('app.durable.SessionLocal', factory)
    issuer = "https://cognito-idp.ap-southeast-2.amazonaws.com/ap-southeast-2_TEST"
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(key.public_key()))
    jwk.update(kid="test-key", alg="RS256", use="sig")
    verifier = TokenVerifier(issuer, "test-client", {"rag/access"})
    monkeypatch.setattr(verifier, "fetch_keys", lambda: [jwk])
    monkeypatch.setattr("app.auth.get_verifier", lambda: verifier)
    monkeypatch.setattr(get_settings(), "upload_dir", tmp_path / "uploads")
    get_settings().upload_dir.mkdir()
    with factory() as db:
        db.add_all([User(id=1, issuer=issuer, subject="A"), User(id=2, issuer=issuer, subject="B"),
                    Workspace(id=1, name="A"), Workspace(id=2, name="B")])
        db.flush()
        db.add_all([Membership(user_id=1, workspace_id=1), Membership(user_id=2, workspace_id=2)])
        db.commit()

    def get_test_db():
        with factory() as db:
            yield db
    app.dependency_overrides[get_db] = get_test_db
    app.state.limiter.enabled = False
    claims = {"sub": "A", "iss": issuer, "client_id": "test-client", "token_use": "access",
              "scope": "rag/access", "iat": int(time.time()), "exp": int(time.time()) + 300}
    token = jwt.encode(claims, key, algorithm="RS256", headers={"kid": "test-key"})
    client = TestClient(app, headers={"Authorization": "Bearer " + token, "X-Workspace-ID": "1"})
    client.test_factory = factory
    def run_queued_job():
        from app.durable import claim, dispatcher
        with factory() as db:
            item = claim(db, dispatcher.owner)
        assert item is not None
        dispatcher.run_one(*item)
    client.run_queued_job = run_queued_job
    client.test_verifier = verifier
    client.test_key = key
    client.test_claims = claims
    try:
        yield client
    finally:
        client.close()
        app.dependency_overrides.clear()
        app.state.limiter.enabled = True
        target.dispose()
