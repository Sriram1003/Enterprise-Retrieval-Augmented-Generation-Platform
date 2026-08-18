from __future__ import annotations

from pathlib import Path

import pytest

# Import chunking service directly — it has no heavy dependencies
from app.services.chunking_service import ChunkingService

# Import OCR service directly — it only needs python-docx and pypdf
from app.services.ocr_service import ExtractionError, OCRService


class TestChunkingService:
    def test_chunk_empty_text(self) -> None:
        service = ChunkingService()
        chunks = service.chunk([])
        assert chunks == []

    def test_chunk_small_text(self) -> None:
        service = ChunkingService(chunk_size=10, overlap=2)
        pages = [(1, "one two three four five")]
        chunks = service.chunk(pages)
        assert len(chunks) >= 1
        assert chunks[0].text == "one two three four five"

    def test_chunk_overlap(self) -> None:
        service = ChunkingService(chunk_size=3, overlap=1)
        pages = [(1, "a b c d e f g")]
        chunks = service.chunk(pages)
        assert len(chunks) >= 2
        assert chunks[0].position == 1
        assert chunks[1].position == 1

    def test_chunk_token_count(self) -> None:
        service = ChunkingService(chunk_size=5, overlap=2)
        pages = [(1, "hello world this is a test of the chunking")]
        chunks = service.chunk(pages)
        for c in chunks:
            assert c.token_count <= 5

    def test_invalid_overlap(self) -> None:
        with pytest.raises(ValueError):
            ChunkingService(chunk_size=5, overlap=10)


class TestOCRService:
    def test_extract_txt(self, tmp_path: Path) -> None:
        txt_file = tmp_path / "test.txt"
        txt_file.write_text("Hello World", encoding="utf-8")
        service = OCRService()
        pages, used_ocr = service.extract(txt_file, "text/plain")
        assert pages == [(1, "Hello World")]
        assert used_ocr is False

    def test_extract_unsupported(self, tmp_path: Path) -> None:
        bad_file = tmp_path / "test.xyz"
        bad_file.write_text("data", encoding="utf-8")
        service = OCRService()
        with pytest.raises(ExtractionError):
            service.extract(bad_file, "application/octet-stream")

    def test_extract_empty_txt(self, tmp_path: Path) -> None:
        txt_file = tmp_path / "empty.txt"
        txt_file.write_text("", encoding="utf-8")
        service = OCRService()
        pages, used_ocr = service.extract(txt_file, "text/plain")
        assert pages == [(1, "")]
        assert used_ocr is False
