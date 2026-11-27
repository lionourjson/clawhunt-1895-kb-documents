"""Real content-type detection by file header (magic numbers).

Work order: allowed types are pdf, docx, pptx, xlsx, html, png, jpg; the real
type is detected from the file header; extension not matching the content
returns 415 (AC1: an exe renamed to .pdf must be rejected with 415).

Detection rules:
- pdf  : starts with "%PDF-";
- png  : starts with \\x89PNG\\r\\n\\x1a\\n;
- jpg  : starts with \\xff\\xd8\\xff;
- docx / pptx / xlsx : OOXML packages all start with the ZIP header
  PK\\x03\\x04, so the header alone cannot separate them — read
  [Content_Types].xml from the archive and look for the package's main
  content type (wordprocessingml / presentationml / spreadsheetml);
- html : decoded text head starts with "<!doctype html" or "<html"
  (whitespace / BOM tolerated, case-insensitive);
- anything else (incl. MZ exe, plain text, empty) -> None -> 415.
"""
import io
import zipfile

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"
JPG_MAGIC = b"\xff\xd8\xff"
PDF_MAGIC = b"%PDF-"
ZIP_MAGIC = b"PK\x03\x04"

OOXML_MARKERS: tuple[tuple[str, str], ...] = (
    ("wordprocessingml.document.main", "docx"),
    ("presentationml.presentation.main", "pptx"),
    ("spreadsheetml.workbook.main", "xlsx"),
    # tolerant fallbacks for producers that shorten the content type
    ("wordprocessingml", "docx"),
    ("presentationml", "pptx"),
    ("spreadsheetml", "xlsx"),
)

ALLOWED_KINDS: frozenset[str] = frozenset({"pdf", "docx", "pptx", "xlsx", "html", "png", "jpg"})
ALLOWED_EXTENSIONS = ALLOWED_KINDS  # extension == kind, exactly the seven listed

_HTML_HINTS = (b"<!doctype html", b"<html")


def extension_of(filename: str) -> str:
    """Lowercase extension without the dot ('' when none)."""
    name = filename.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    if "." not in name:
        return ""
    return name.rsplit(".", 1)[-1].strip().lower()


def detect_kind(data: bytes) -> str | None:
    """Real type by header; None when it cannot be identified."""
    import io

    return detect_kind_from_file(io.BytesIO(data))


def detect_kind_from_file(handle) -> str | None:
    """Inspect a seekable upload without materializing its whole contents."""
    start = handle.tell()
    try:
        head = handle.read(512)
        if head.startswith(PDF_MAGIC):
            return "pdf"
        if head.startswith(PNG_MAGIC):
            return "png"
        if head.startswith(JPG_MAGIC):
            return "jpg"
        if head.startswith(ZIP_MAGIC):
            handle.seek(start)
            return _detect_ooxml_file(handle)
        normalized = head.lstrip(b"\xef\xbb\xbf \t\r\n").lower()
        return "html" if any(normalized.startswith(h) for h in _HTML_HINTS) else None
    finally:
        handle.seek(start)


def _detect_ooxml_file(handle) -> str | None:
    try:
        with zipfile.ZipFile(handle) as zf:
            actual = next(
                (name for name in zf.namelist() if name.lower() == "[content_types].xml"),
                None,
            )
            if actual is None:
                return None
            head = zf.read(actual)[:65536].decode("utf-8", errors="ignore").lower()
    except (zipfile.BadZipFile, OSError, ValueError):
        return None
    for marker, kind in OOXML_MARKERS:
        if marker in head:
            return kind
    return None


def _detect_ooxml(data: bytes) -> str | None:
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = zf.namelist()
            target = "[Content_Types].xml"
            # some producers nest the marker file; find it anywhere
            actual = next((n for n in names if n.lower() == target.lower()), None)
            if actual is None:
                return None
            head = zf.read(actual)[:65536].decode("utf-8", errors="ignore").lower()
    except (zipfile.BadZipFile, OSError, ValueError):
        return None
    for marker, kind in OOXML_MARKERS:
        if marker in head:
            return kind
    return None


def _detect_html(data: bytes) -> str | None:
    head = data[:512].lstrip(b"\xef\xbb\xbf \t\r\n").lower()
    return "html" if any(head.startswith(h) for h in _HTML_HINTS) else None
