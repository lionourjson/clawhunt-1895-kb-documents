"""AC4: an audit record is written for every successful upload (operator,
document, version, file summary).  Failed attempts do not audit."""
import hashlib

from tests.files import minimal_pdf, minimal_png
from tests.helpers import doc_form, upload
from tests.conftest import HEADERS_FD, HEADERS_KM


def test_create_writes_one_audit_record(client, audit_stub):
    data = minimal_pdf()
    response = upload(client, HEADERS_KM, "handbook.pdf", data, doc_form())
    assert response.status_code == 201
    body = response.json()["data"]

    assert len(audit_stub.entries) == 1
    entry = audit_stub.entries[0]
    assert entry["action"] == "kb.document.upload"
    assert entry["operator"] == "user-km-001"
    assert entry["document_id"] == body["document_id"]
    assert entry["version_no"] == 1
    summary = entry["file_summary"]
    assert summary["file_name"] == "handbook.pdf"
    assert summary["content_kind"] == "pdf"
    assert summary["size_bytes"] == len(data)
    assert summary["sha256"] == hashlib.sha256(data).hexdigest()
    assert summary["storage_key"] == body["storage_key"]


def test_version_upload_writes_a_second_audit_record(client, audit_stub):
    doc = upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(), doc_form())
    document_id = doc.json()["data"]["document_id"]
    v2_data = minimal_png()
    v2 = upload(client, HEADERS_KM, "cover.png", v2_data,
                None, f"/api/kb/documents/{document_id}/versions")
    assert v2.status_code == 201

    assert len(audit_stub.entries) == 2
    second = audit_stub.entries[1]
    assert second["operator"] == "user-km-001"
    assert second["document_id"] == document_id
    assert second["version_no"] == 2
    assert second["file_summary"]["content_kind"] == "png"
    assert second["file_summary"]["sha256"] == hashlib.sha256(v2_data).hexdigest()


def test_failed_attempts_do_not_audit(client, audit_stub):
    upload(client, HEADERS_FD, "handbook.pdf", minimal_pdf(), doc_form())  # 403
    upload(client, HEADERS_KM, "app.exe", b"MZ...", doc_form())            # 415
    upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(), doc_form())  # the one success
    upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(),
           doc_form(), "/api/kb/documents/00000000-0000-4000-8000-00000000dead/versions")  # 404
    assert len(audit_stub.entries) == 1
