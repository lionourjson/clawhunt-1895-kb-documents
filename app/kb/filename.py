"""File-name cleaning for the storage key.

Work order: the storage key is ``kb/{org_id}/{document_id}/{version_no}/{原文件名}``
and the original file name must be cleaned of path traversal (AC5: "The
storage key is cleaned when the file name contains ../").

Rules (pure function, unit-tested in tests/test_filename.py):
- split on both separators (/ and \\) and keep only the last segment, so
  "../evil.pdf", "..\\..\\evil.pdf", "/abs/evil.pdf", "C:/x/evil.pdf" all
  collapse to "evil.pdf";
- ":" (drive-letter separator) is removed;
- a segment that is empty, "." or ".." (e.g. the name was "..") falls back to
  "file";
- control characters are removed, length is capped at 255 bytes.
"""
import re

_CTRL = re.compile(r"[\x00-\x1f\x7f]")
_MAX_LEN = 255
_FALLBACK = "file"


def sanitize_filename(name: str) -> str:
    if not name:
        return _FALLBACK
    normalized = name.replace("\\", "/")
    segment = normalized.rsplit("/", 1)[-1]
    segment = segment.replace(":", "")
    segment = _CTRL.sub("", segment).strip().strip(".")
    if segment in ("", ".", ".."):
        return _FALLBACK
    if len(segment.encode("utf-8")) > _MAX_LEN:
        while len(segment.encode("utf-8")) > _MAX_LEN:
            segment = segment[:-1]
    return segment


def storage_key(org_id: str, document_id: str, version_no: int, filename: str) -> str:
    """kb/{org_id}/{document_id}/{version_no}/{cleaned original file name}."""
    return f"kb/{org_id}/{document_id}/{version_no}/{sanitize_filename(filename)}"
