from pathlib import Path
from types import SimpleNamespace
import yaml

import pytest
from fastapi.testclient import TestClient

from app.backup import _reject_links, verify
from app.main import app
from app.durable import dispatcher


def test_hardened_compose_keeps_internal_services_private():
    config = yaml.safe_load((Path(__file__).parents[2] / 'compose.hardened.yaml').read_text())
    backend = config['services']['backend']
    ollama = config['services']['ollama']
    assert backend['ports'] == ['127.0.0.1:18065:8000']
    assert 'ports' not in ollama
    assert backend['read_only'] and backend['user'] == '10001:10001'
    assert backend['cap_drop'] == ['ALL']
    assert 'no-new-privileges:true' in backend['security_opt']
    assert config['networks']['private']['internal'] is True
    for service in (backend, ollama):
        assert not service.get('privileged', False)
        assert all('/var/run/docker.sock' not in volume for volume in service['volumes'])


def test_public_liveness_and_readiness_do_not_expose_configuration(monkeypatch):
    app.state.ready = False
    client = TestClient(app)
    assert client.get('/live').json() == {'status': 'alive'}
    response = client.get('/ready')
    assert response.status_code == 503
    assert response.json() == {'status': 'degraded'}


def test_readiness_rejects_incompatible_schema(monkeypatch):
    app.state.ready = True
    monkeypatch.setattr(dispatcher, 'thread', SimpleNamespace(is_alive=lambda: True))
    dispatcher.stop_event.clear()
    monkeypatch.setattr('app.main.require_current_schema', lambda engine: (_ for _ in ()).throw(RuntimeError('private schema path')))
    response = TestClient(app).get('/ready')
    assert response.status_code == 503
    assert response.json() == {'status': 'degraded'}
    app.state.ready = False


def test_backup_source_symlink_rejected(tmp_path):
    source = tmp_path / 'source'
    source.mkdir()
    target = tmp_path / 'private.txt'
    target.write_text('synthetic')
    try:
        (source / 'link').symlink_to(target)
    except (OSError, NotImplementedError):
        pytest.skip('Symlink creation unavailable on this host')
    with pytest.raises(ValueError, match='Symlink'):
        _reject_links(source)


def test_backup_manifest_traversal_rejected(tmp_path):
    backup = tmp_path / 'backup'
    backup.mkdir()
    (backup / 'manifest.json').write_text('{"format": 1, "embedding_model": "BAAI/bge-small-en-v1.5", "collection": "documents", "files": {"../outside": {"size": 0, "sha256": "x"}}}')
    with pytest.raises(ValueError, match='Invalid backup component path'):
        verify(backup)
