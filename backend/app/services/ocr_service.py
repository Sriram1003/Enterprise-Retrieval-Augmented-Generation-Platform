from __future__ import annotations

from pathlib import Path

from docx import Document as DocxDocument
from pypdf import PdfReader


class ExtractionError(RuntimeError):
    pass


class OCRService:
    def extract(self, file_path: Path, content_type: str) -> tuple[list[tuple[int, str]], bool]:
        suffix = file_path.suffix.lower()
        if suffix == ".txt" or content_type == "text/plain":
            return [(1, file_path.read_text(encoding="utf-8", errors="replace").strip())], False
        if suffix == ".docx":
            document = DocxDocument(file_path)
            return [(1, "\n".join(p.text for p in document.paragraphs).strip())], False
        if suffix == ".pdf" or content_type == "application/pdf":
            text = self._extract_pdf_text(file_path)
            if text:
                return text, False
            return self._ocr_pdf(file_path), True
        raise ExtractionError("Only PDF, DOCX, and TXT files are supported")

    def _extract_pdf_text(self, file_path: Path) -> list[tuple[int, str]]:
        try:
            reader = PdfReader(str(file_path))
            pages = []
            for i, page in enumerate(reader.pages):
                text = (page.extract_text() or "").strip()
                if text:
                    pages.append((i + 1, text))
            return pages
        except Exception as exc:
            raise ExtractionError(f"PDF extraction failed: {exc}") from exc

    def _ocr_pdf(self, file_path: Path) -> list[tuple[int, str]]:
        try:
            import pytesseract
            from pdf2image import convert_from_path
        except ImportError as exc:
            raise ExtractionError("OCR dependencies are unavailable") from exc
        try:
            images = convert_from_path(str(file_path), dpi=200)
            pages = []
            for i, image in enumerate(images):
                text = pytesseract.image_to_string(image).strip()
                if text:
                    pages.append((i + 1, text))
        except Exception as exc:
            raise ExtractionError(f"OCR failed: {exc}") from exc
        if not pages:
            raise ExtractionError("OCR produced no readable text")
        return pages
