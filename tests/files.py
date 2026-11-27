"""Minimal valid file bodies for the seven allowed kinds + negative samples.

All bytes are generated here in-memory (no fixtures on disk, nothing real):
- pdf  : "%PDF-1.4" header + padding;
- png  : the 8-byte PNG magic + a fake IHDR chunk;
- jpg  : the 3-byte JPEG magic (SOI + marker);
- html : an HTML5 doctype document;
- docx / pptx / xlsx : OOXML ZIP packages whose [Content_Types].xml declares
  the matching main content type (that is what app/kb/content_types.py reads);
- exe  : MZ header (Windows executable) — the AC1 negative sample.
"""
import io
import zipfile

CT_TEMPL = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.{}.main+xml"/>'
    "</Types>"
)

OOXML_MAIN = {
    "docx": "wordprocessingml.document",
    "pptx": "presentationml.presentation",
    "xlsx": "spreadsheetml.workbook",
}


def minimal_pdf(size: int = 256) -> bytes:
    head = b"%PDF-1.4\n1 0 obj<</Type/Catalog>>endobj\ntrailer<<>>\n%%EOF\n"
    return head + b"\x00" * max(0, size - len(head))


def minimal_png() -> bytes:
    ihdr_len = b"\x00\x00\x00\x0d"
    ihdr_type = b"IHDR"
    ihdr_data = b"\x00\x00\x00\x01\x00\x00\x00\x01\x08\x06\x00\x00\x00"
    ihdr_crc = b"\x1f\x15\xc4\x89"
    return b"\x89PNG\r\n\x1a\n" + ihdr_len + ihdr_type + ihdr_data + ihdr_crc


def minimal_jpg() -> bytes:
    return b"\xff\xd8\xff\xe0\x00\x10JFIF\x00" + b"\x00" * 16


def minimal_html() -> bytes:
    return (
        b"<!DOCTYPE html>\n<html lang=\"en\"><head><title>KB sample</title></head>"
        b"<body><p>Fictional sample document.</p></body></html>\n"
    )


def minimal_ooxml(kind: str) -> bytes:
    main = OOXML_MAIN[kind]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", CT_TEMPL.format(main))
        zf.writestr("_rels/.rels", "<Relationships/>")
        zf.writestr("content.xml", "<xml/>")
    return buf.getvalue()


def minimal_docx() -> bytes:
    return minimal_ooxml("docx")


def minimal_pptx() -> bytes:
    return minimal_ooxml("pptx")


def minimal_xlsx() -> bytes:
    return minimal_ooxml("xlsx")


def exe_bytes(size: int = 128) -> bytes:
    return b"MZ\x90\x00\x03" + b"\x00" * max(0, size - 5)
