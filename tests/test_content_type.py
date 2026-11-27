"""AC1 + type rules: real content type is detected from the file header;
extension not matching the content returns 415."""
import io
import zipfile

import pytest

from tests.files import (
    exe_bytes,
    minimal_docx,
    minimal_html,
    minimal_jpg,
    minimal_pdf,
    minimal_png,
    minimal_pptx,
    minimal_xlsx,
)
from tests.helpers import doc_form, upload
from tests.conftest import HEADERS_KM

from app.kb.content_types import detect_kind


def test_exe_renamed_to_pdf_is_rejected_with_415(client):
    """AC1: rename the exe file to .pdf, upload -> 415."""
    response = upload(client, HEADERS_KM, "looks-like.pdf", exe_bytes(), doc_form())
    assert response.status_code == 415
    body = response.json()
    assert body["code"] == 41500
    assert "could not be identified" in body["message"]


def test_docx_renamed_to_pdf_is_rejected_with_415(client):
    response = upload(client, HEADERS_KM, "doc.pdf", minimal_docx(), doc_form())
    assert response.status_code == 415
    assert response.json()["code"] == 41500
    assert "docx" in response.json()["message"]


def test_pdf_renamed_to_png_is_rejected_with_415(client):
    response = upload(client, HEADERS_KM, "img.png", minimal_pdf(), doc_form())
    assert response.status_code == 415
    assert "png" in response.json()["message"]


def test_unlisted_extension_txt_is_rejected_with_415(client):
    response = upload(client, HEADERS_KM, "notes.txt", b"plain text", doc_form())
    assert response.status_code == 415
    assert response.json()["code"] == 41500


def test_missing_extension_and_empty_content_are_rejected_with_415(client):
    response = upload(client, HEADERS_KM, "noext", minimal_html(), doc_form())
    assert response.status_code == 415

    empty = upload(client, HEADERS_KM, "empty.pdf", b"", doc_form())
    assert empty.status_code == 415
    assert empty.json()["code"] == 41500


@pytest.mark.parametrize(
    "name,data,kind",
    [
        pytest.param("handbook.pdf", minimal_pdf(), "pdf", id="pdf"),
        pytest.param("handbook.docx", minimal_docx(), "docx", id="docx"),
        pytest.param("deck.pptx", minimal_pptx(), "pptx", id="pptx"),
        pytest.param("sheet.xlsx", minimal_xlsx(), "xlsx", id="xlsx"),
        pytest.param("page.html", minimal_html(), "html", id="html"),
        pytest.param("photo.png", minimal_png(), "png", id="png"),
        pytest.param("photo.jpg", minimal_jpg(), "jpg", id="jpg"),
    ],
)
def test_every_allowed_kind_is_accepted(client, name, data, kind):
    response = upload(client, HEADERS_KM, name, data, doc_form())
    assert response.status_code == 201, response.text
    body = response.json()["data"]
    assert body["content_kind"] == kind
    assert body["storage_key"].endswith("/" + name)


def test_ooxml_type_detection_reads_only_bounded_member_prefix(monkeypatch):
    payload = io.BytesIO()
    xml = (
        b"<Types><Override ContentType=\"application/vnd.openxmlformats-officedocument."
        b"wordprocessingml.document.main+xml\"/>"
        + b" " * (2 * 1024 * 1024)
        + b"</Types>"
    )
    with zipfile.ZipFile(payload, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", xml)

    original_open = zipfile.ZipFile.open
    requested_sizes = []

    class BoundedReader:
        def __init__(self, reader):
            self.reader = reader

        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.reader.close()

        def read(self, size=-1):
            requested_sizes.append(size)
            assert 0 <= size <= 65537
            return self.reader.read(size)

    def guarded_open(archive, name, *args, **kwargs):
        reader = original_open(archive, name, *args, **kwargs)
        if getattr(name, "filename", name) == "[Content_Types].xml":
            return BoundedReader(reader)
        return reader

    monkeypatch.setattr(zipfile.ZipFile, "open", guarded_open)
    assert detect_kind(payload.getvalue()) == "docx"
    assert requested_sizes == [65537]


def test_detect_kind_unit_samples():
    assert detect_kind(exe_bytes()) is None
    assert detect_kind(minimal_pdf()) == "pdf"
    assert detect_kind(minimal_png()) == "png"
    assert detect_kind(minimal_jpg()) == "jpg"
    assert detect_kind(minimal_docx()) == "docx"
    assert detect_kind(minimal_pptx()) == "pptx"
    assert detect_kind(minimal_xlsx()) == "xlsx"
    assert detect_kind(minimal_html()) == "html"
    assert detect_kind(b"") is None
    assert detect_kind(b"PK\x03\x04not-a-package") is None
