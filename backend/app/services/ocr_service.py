from __future__ import annotations
from pathlib import Path
import math
import tempfile
import time
import os
from threading import Timer
from docx import Document as DocxDocument
from pypdf import PdfReader
from app.config import get_settings
from app.protection import ResourceError
from app.services.file_validation import validate_file
from app.workers import active_worker, remote


class ExtractionError(ResourceError):
    def __init__(self, message):
        super().__init__('invalid_document', message, 422)


class OCRService:
    def extract(self, file_path: Path, content_type: str) -> tuple[list[tuple[int, str]], bool]:
        if active_worker.get():
            return remote('extract', file_path, content_type)
        if file_path.suffix.lower() not in {'.txt', '.pdf', '.docx'}:
            raise ExtractionError('Only PDF, DOCX, and TXT files are supported')
        validate_file(file_path)
        s = get_settings()
        try:
            suffix = file_path.suffix.lower()
            if suffix == '.txt':
                pages, used_ocr = [(1, file_path.read_text(encoding='utf-8-sig').strip())], False
            elif suffix == '.docx':
                document = DocxDocument(file_path)
                text = []
                length = 0
                for paragraph in document.paragraphs:
                    length += len(paragraph.text) + 1
                    if length > s.max_extracted_chars:
                        raise ExtractionError('Extracted text limit exceeded.')
                    text.append(paragraph.text)
                pages, used_ocr = [(1, '\n'.join(text).strip())], False
            elif suffix == '.pdf':
                pages, used_ocr = self._pdf(file_path)
            else:
                raise ExtractionError('Only PDF, DOCX, and TXT files are supported')
            if sum(len(text) for _, text in pages) > s.max_extracted_chars:
                raise ExtractionError('Extracted text limit exceeded.')
            return pages, used_ocr
        except ResourceError:
            raise
        except Exception:
            raise ExtractionError('Document parsing failed. Check the file format or use a smaller document.') from None

    def _pdf(self, path):
        s = get_settings()
        reader = PdfReader(str(path), strict=True)
        if reader.is_encrypted:
            raise ExtractionError('Encrypted PDFs are not supported.')
        count = len(reader.pages)
        if count > s.max_pdf_pages:
            raise ExtractionError('PDF page limit exceeded.')
        pages, scanned, length = [], 0, 0
        for index, page in enumerate(reader.pages):
            width, height = float(page.mediabox.width), float(page.mediabox.height)
            if not math.isfinite(width*height) or min(width,height) <= 0 or max(width,height) > 14400:
                raise ExtractionError('PDF page dimensions exceed supported limits.')
            text = (page.extract_text() or '').strip()
            if not text:
                scanned += 1
                if scanned > s.max_ocr_pages:
                    raise ExtractionError('OCR page limit exceeded.')
                text = self._ocr_page(path, index + 1)
                if not text:
                    raise ExtractionError('OCR could not read a page. The document was not indexed.')
            length += len(text)
            if length > s.max_extracted_chars:
                raise ExtractionError('Extracted text limit exceeded.')
            pages.append((index+1, text))
        if not any(text for _, text in pages):
            raise ExtractionError('No readable text was found.')
        return pages, bool(scanned)

    def _ocr_page(self, path, page):
        import pytesseract
        from pdf2image import convert_from_path
        from PIL import Image
        s = get_settings()
        started = time.monotonic()
        edge = min(s.max_image_dimension, int(math.sqrt(s.max_image_pixels)))
        from app.workers import isolated_process
        # Covers pdfinfo as well as rendering/Tesseract. Only a contained worker may exit.
        watchdog = Timer(s.ocr_page_timeout_seconds, lambda: os._exit(124)) if isolated_process else None
        if watchdog:
            watchdog.daemon = True
            watchdog.start()
        try:
            return self._render_and_read(path, page, edge, started)
        finally:
            if watchdog:
                watchdog.cancel()

    def _render_and_read(self, path, page, edge, started):
        import pytesseract
        from pdf2image import convert_from_path
        from PIL import Image
        s = get_settings()
        with tempfile.TemporaryDirectory(prefix='rag-ocr-') as folder:
            try:
                images = convert_from_path(str(path), dpi=150, first_page=page, last_page=page,
                    size=edge, thread_count=1, fmt='png', output_folder=folder, paths_only=True,
                    timeout=s.ocr_page_timeout_seconds)
                if len(images) != 1:
                    raise ExtractionError('PDF page rendering failed.')
                with Image.open(images[0]) as image:
                    if max(image.size) > s.max_image_dimension or image.width*image.height > s.max_image_pixels:
                        raise ExtractionError('Rendered image limit exceeded.')
                    remaining = s.ocr_page_timeout_seconds - (time.monotonic()-started)
                    if remaining <= 0:
                        raise TimeoutError()
                    return pytesseract.image_to_string(image, timeout=remaining).strip()
            except ResourceError:
                raise
            except Exception:
                raise ResourceError('ocr_failed', 'OCR failed or exceeded the page time limit.', 422) from None
