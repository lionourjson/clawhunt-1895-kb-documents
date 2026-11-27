"""AC2: exceeding KB_MAX_FILE_MB returns 413; a second upload of the same file
into the same document returns 409 with the existing version number."""
import io

import pytest

from app.errors import AppError
from app.kb.service import _stage_upload

from tests.files import minimal_pdf
from tests.helpers import doc_form, sha256, upload
from tests.conftest import HEADERS_KM

BIG = minimal_pdf(size=1200 * 1024)  # 1.2 MB


def test_oversize_returns_413_when_limit_is_1mb(client, monkeypatch):
    monkeypatch.setenv("KB_MAX_FILE_MB", "1")
    response = upload(client, HEADERS_KM, "big.pdf", BIG, doc_form())
    assert response.status_code == 413
    body = response.json()
    assert body["code"] == 41300
    assert body["data"]["limit_mb"] == 1


def test_upload_stream_is_read_once_without_rewind_and_stops_at_limit_plus_one():
    class OnePassStream:
        def __init__(self, data):
            self.reader = io.BytesIO(data)
            self.read_requests = []
            self.bytes_returned = 0

        def read(self, size=-1):
            self.read_requests.append(size)
            result = self.reader.read(size)
            self.bytes_returned += len(result)
            return result

        def seek(self, *args):
            raise AssertionError("original multipart stream must not be rewound")

    stream = OnePassStream(b"%PDF-" + b"x" * 2_000_000)
    with pytest.raises(AppError) as caught:
        with _stage_upload(stream, 1):
            pytest.fail("oversized data must be rejected before staging completes")

    assert caught.value.status_code == 413
    assert stream.bytes_returned == 1_000_001
    assert max(stream.read_requests) <= 1_000_001


def test_file_at_exact_decimal_mb_limit_is_accepted(client, monkeypatch):
    """Exactly 1 MB (1,000,000 bytes) is accepted."""
    monkeypatch.setenv("KB_MAX_FILE_MB", "1")
    exact_limit = minimal_pdf(size=1_000_000)
    response = upload(client, HEADERS_KM, "exact.pdf", exact_limit, doc_form())
    assert response.status_code == 201, response.text
    assert response.json()["data"]["size_bytes"] == 1_000_000


def test_file_one_byte_over_decimal_mb_limit_returns_413(client, monkeypatch):
    monkeypatch.setenv("KB_MAX_FILE_MB", "1")
    over_limit = minimal_pdf(size=1_000_001)
    response = upload(client, HEADERS_KM, "over.pdf", over_limit, doc_form())
    assert response.status_code == 413
    assert response.json()["data"]["limit_mb"] == 1


def test_invalid_env_value_falls_back_to_50(client, monkeypatch):
    monkeypatch.setenv("KB_MAX_FILE_MB", "not-a-number")
    response = upload(client, HEADERS_KM, "big.pdf", BIG, doc_form())
    assert response.status_code == 201, response.text


def test_second_upload_of_same_file_returns_409_with_existing_version(client, storage):
    first = upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(), doc_form())
    assert first.status_code == 201
    document_id = first.json()["data"]["document_id"]

    second = upload(
        client, HEADERS_KM, "handbook.pdf", minimal_pdf(),
        None, f"/api/kb/documents/{document_id}/versions",
    )
    assert second.status_code == 409
    body = second.json()
    assert body["code"] == 40900
    assert body["data"]["existing_version_no"] == 1
    assert body["data"]["sha256"] == sha256(minimal_pdf())
    # 409 means nothing new was stored: only the v1 file exists for this doc
    assert not storage.exists(f"kb/org-demo/{document_id}/2/handbook.pdf")
    assert storage.exists(f"kb/org-demo/{document_id}/1/handbook.pdf")


def test_duplicate_creates_no_extra_version(client, api_session, audit_stub):
    from app.models.business import KbDocumentVersion, KbInventoryTask

    first = upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(), doc_form())
    document_id = first.json()["data"]["document_id"]
    upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(),
           None, f"/api/kb/documents/{document_id}/versions")

    versions = api_session.query(KbDocumentVersion).count()
    tasks = api_session.query(KbInventoryTask).count()
    assert versions == 1
    assert tasks == 1
    assert len(audit_stub.entries) == 1  # only the successful first upload


def test_same_content_in_another_document_is_allowed(client):
    """The work-order rule is per document ('同一文档内')."""
    r1 = upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(), doc_form())
    r2 = upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(),
                doc_form(title="Second fictional handbook"))
    assert r1.status_code == 201
    assert r2.status_code == 201
    assert r1.json()["data"]["document_id"] != r2.json()["data"]["document_id"]


def test_older_version_content_conflicts_after_v2(client):
    from tests.files import minimal_png

    doc = upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(), doc_form())
    document_id = doc.json()["data"]["document_id"]
    v2 = upload(client, HEADERS_KM, "cover.png", minimal_png(),
                None, f"/api/kb/documents/{document_id}/versions")
    assert v2.status_code == 201
    assert v2.json()["data"]["version_no"] == 2

    again_v1 = upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(),
                      None, f"/api/kb/documents/{document_id}/versions")
    assert again_v1.status_code == 409
    assert again_v1.json()["data"]["existing_version_no"] == 1
