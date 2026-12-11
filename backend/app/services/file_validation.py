from pathlib import Path
import re
import stat
import unicodedata
import zipfile
from xml.etree import ElementTree
from app.config import get_settings
from app.protection import ResourceError


def filename_type(filename):
    if (not filename or any(unicodedata.category(c).startswith('C') for c in filename)
            or len(filename.encode('utf-8')) > 180 or filename != filename.strip()
            or any(ord(c) < 32 or ord(c) == 127 for c in filename)
            or any(c in filename for c in '/\\:<>"|?*') or filename.endswith('.')
            or re.match(r'^(con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)', filename, re.I)):
        raise ResourceError('invalid_filename', 'Use a short filename without paths or special characters.', 400)
    suffix = Path(filename).suffix.lower()
    types = {'.pdf': 'application/pdf', '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document', '.txt':'text/plain'}
    if suffix not in types:
        raise ResourceError('unsupported_file', 'Only PDF, DOCX and UTF-8 TXT files are supported.', 415)
    return types[suffix]


def validate_docx(path):
    s = get_settings()
    try:
        with zipfile.ZipFile(path) as archive:
            entries = archive.infolist()
            names = [entry.filename for entry in entries]
            if len(entries) > s.max_docx_entries or len(names) != len(set(names)):
                raise ResourceError('archive_limit', 'DOCX archive has too many or duplicate entries.')
            if not {'[Content_Types].xml','word/document.xml','_rels/.rels'}.issubset(names):
                raise ValueError('Not DOCX')
            total = 0
            for entry in entries:
                if (entry.flag_bits & 1 or entry.filename.startswith(('/', '\\')) or '..' in Path(entry.filename).parts
                        or '\\' in entry.filename or stat.S_ISLNK(entry.external_attr >> 16)):
                    raise ValueError('Unsafe archive')
                if entry.file_size > s.max_docx_expanded_mb*1024*1024 or entry.file_size/max(entry.compress_size,1) > s.max_zip_ratio:
                    raise ResourceError('archive_limit', 'DOCX decompression limit exceeded.')
                data = bytearray() if entry.filename.endswith(('.xml','.rels')) else None
                with archive.open(entry) as stream:
                    while part := stream.read(65536):
                        total += len(part)
                        if total > s.max_docx_expanded_mb*1024*1024:
                            raise ResourceError('archive_limit', 'DOCX decompression limit exceeded.')
                        if data is not None:
                            data.extend(part)
                if data is not None:
                    xml_markers = data.replace(b'\x00', b'').upper()
                    if b'<!DOCTYPE' in xml_markers or b'<!ENTITY' in xml_markers:
                        raise ValueError('Unsafe XML')
                    root = ElementTree.fromstring(data)
                    if entry.filename.endswith('.rels') and any(node.attrib.get('TargetMode') == 'External' for node in root):
                        raise ValueError('External relationship')
    except ResourceError:
        raise
    except Exception:
        raise ResourceError('invalid_docx', 'The DOCX file is malformed or contains unsupported active/external content.') from None


def validate_file(path):
    s = get_settings()
    if path.stat().st_size > s.max_upload_size_mb * 1024 * 1024:
        raise ResourceError('file_too_large', 'Document exceeds the configured file size limit.', 413)
    with path.open('rb') as stream:
        signature = stream.read(8)
    if path.suffix.lower() == '.pdf':
        if not signature.startswith(b'%PDF-'):
            raise ResourceError('invalid_pdf', 'The file is not a valid PDF.', 415)
    elif path.suffix.lower() == '.docx':
        if not signature.startswith(b'PK\x03\x04'):
            raise ResourceError('invalid_docx', 'The file is not a valid DOCX.', 415)
        validate_docx(path)
    elif path.suffix.lower() == '.txt':
        try:
            text = path.read_text(encoding='utf-8-sig')
            if any(ord(c) < 32 and c not in '\n\r\t\f' for c in text):
                raise ValueError('Binary text')
            if signature.startswith((b'%PDF-', b'PK\x03\x04', b'MZ', b'\x89PNG')):
                raise ValueError('Spoofed file')
        except (UnicodeError, ValueError):
            raise ResourceError('invalid_text', 'TXT files must contain valid UTF-8 text, not binary content.', 415) from None
    else:
        raise ResourceError('unsupported_file', 'Only PDF, DOCX and TXT files are supported.', 415)
