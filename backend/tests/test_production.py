from __future__ import annotations

import pytest
from app.protection import ResourceError
from app.config import get_settings
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from fastapi.testclient import TestClient

from app.main import app
from app.schemas import RetrievedChunk
from app.services.rag_service import RAGService
from app.services.vector_service import VectorService, get_qdrant_client


def test_rag_service_ollama_routing(monkeypatch):
    monkeypatch.setattr("app.services.rag_service.settings.llm_provider", "ollama")
    monkeypatch.setattr("app.services.rag_service.settings.llm_model", "llama3.2:3b")
    monkeypatch.setattr("app.services.rag_service.settings.ollama_base_url", "http://localhost:11434")

    mock_client = MagicMock()
    mock_client.chat.return_value = {"message": {"content": "Grounded answer [S1]"}}

    with patch("ollama.Client", return_value=mock_client) as mock_ctor:
        rag = RAGService()
        chunks = [
            RetrievedChunk(
                document_id=1,
                document_name="doc.pdf",
                chunk_id=10,
                chunk_position=1,
                text="Sample grounded text.",
                similarity_score=0.95,
                keyword_score=0.80,
            )
        ]
        answer, sources = rag.generate("What is this?", chunks)

    mock_ctor.assert_called_once_with(host="http://localhost:11434", timeout=get_settings().llm_timeout_seconds)
    mock_client.chat.assert_called_once()
    assert "Grounded answer" in answer
    assert len(sources) == 1


def test_rag_service_ollama_unreachable(monkeypatch):
    monkeypatch.setattr("app.services.rag_service.settings.llm_provider", "ollama")
    monkeypatch.setattr("app.services.rag_service.settings.llm_model", "llama3.2:3b")
    monkeypatch.setattr("app.services.rag_service.settings.ollama_base_url", "http://localhost:11434")

    with patch("ollama.Client", side_effect=ConnectionError("Connection refused")):
        rag = RAGService()
        with pytest.raises(ResourceError) as error:
            rag.generate("Hello?", [])

    assert error.value.status == 502
    assert "unavailable" in error.value.message


def test_vector_service_local_and_cloud(monkeypatch):
    get_qdrant_client.cache_clear()
    with patch("app.services.vector_service.QdrantClient") as mock_qdrant:
        mock_instance = MagicMock()
        mock_instance.collection_exists.return_value = True
        mock_qdrant.return_value = mock_instance

        monkeypatch.setattr("app.services.vector_service.settings.qdrant_url", None)
        VectorService(dimension=384)
        mock_qdrant.assert_called_with(path=str(get_settings().qdrant_path), force_disable_check_same_thread=True)

    get_qdrant_client.cache_clear()
    with patch("app.services.vector_service.QdrantClient") as mock_qdrant:
        mock_instance = MagicMock()
        mock_instance.collection_exists.return_value = True
        mock_qdrant.return_value = mock_instance

        monkeypatch.setattr("app.services.vector_service.settings.qdrant_url", "https://example.qdrant.io:6333")
        monkeypatch.setattr("app.services.vector_service.settings.qdrant_api_key", "secret-key")
        VectorService(dimension=384)
        mock_qdrant.assert_called_with(url="https://example.qdrant.io:6333", api_key="secret-key", timeout=5)

    get_qdrant_client.cache_clear()


def test_upload_guardrails_415_and_413(monkeypatch, authorized_client):
    client = authorized_client

    # 415 Unsupported Media Type
    resp_415 = client.post(
        "/api/documents/upload",
        files={"file": ("malware.exe", b"binary", "application/octet-stream")},
    )
    assert resp_415.status_code == 415

    # 413 Payload Too Large (set limit to 1 MB and upload > 1 MB)
    monkeypatch.setattr(
        "app.routes.documents.get_settings",
        lambda: SimpleNamespace(max_upload_size_mb=1),
    )
    oversized = b"a" * (1024 * 1024 + 10)
    resp_413 = client.post(
        "/api/documents/upload",
        files={"file": ("large.txt", oversized, "text/plain")},
    )
    assert resp_413.status_code == 413


def test_health_endpoint_structure():
    client = TestClient(app)
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert "status" in data
    assert set(data) == {"status"}
