"""AC3: the front-desk account gets 403; the knowledge manager gets 201 and a
queued ingestion task.  Operation specialist / manager are allowed too."""
from sqlalchemy import select

from app.models.business import KbDocument, KbInventoryTask
from tests.files import minimal_pdf
from tests.helpers import doc_form, upload
from tests.conftest import (
    HEADERS_FD,
    HEADERS_KM,
    HEADERS_OM,
    HEADERS_OS,
    HEADERS_UNKNOWN,
    HEADERS_VIEW,
)


def test_front_desk_is_403(client):
    response = upload(client, HEADERS_FD, "handbook.pdf", minimal_pdf(), doc_form())
    assert response.status_code == 403
    assert response.json()["code"] == 40300


def test_front_desk_gets_403_before_malformed_multipart_is_parsed(client):
    response = client.post(
        "/api/kb/documents",
        headers={**HEADERS_FD, "Content-Type": "multipart/form-data; boundary=broken"},
        content=b"not a valid multipart body",
    )
    assert response.status_code == 403
    assert response.json()["code"] == 40300


def test_front_desk_gets_403_before_file_size_or_type_checks(client, monkeypatch):
    monkeypatch.setenv("KB_MAX_FILE_MB", "1")
    response = upload(client, HEADERS_FD, "payload.pdf", b"MZ" + b"x" * 1_100_000, doc_form())
    assert response.status_code == 403
    assert response.json()["code"] == 40300


def test_member_viewer_is_403(client):
    response = upload(client, HEADERS_VIEW, "handbook.pdf", minimal_pdf(), doc_form())
    assert response.status_code == 403


def test_unknown_user_is_403(client):
    response = upload(client, HEADERS_UNKNOWN, "handbook.pdf", minimal_pdf(), doc_form())
    assert response.status_code == 403


def test_spoofed_identity_headers_are_not_authenticated(client, monkeypatch):
    from app import dependencies
    from app.main import app

    monkeypatch.delenv("KB_ENABLE_HEADER_IDENTITY_STUB", raising=False)
    test_override = app.dependency_overrides.pop(dependencies.get_user_context)
    try:
        response = upload(
            client,
            HEADERS_KM,
            "handbook.pdf",
            minimal_pdf(),
            doc_form(),
        )
    finally:
        app.dependency_overrides[dependencies.get_user_context] = test_override

    assert response.status_code == 422
    assert response.json()["code"] == 42200


def test_forbidden_attempt_writes_nothing(client, api_session, audit_stub):
    upload(client, HEADERS_FD, "handbook.pdf", minimal_pdf(), doc_form())
    assert api_session.query(KbDocument).count() == 0
    assert api_session.query(KbInventoryTask).count() == 0
    assert audit_stub.entries == []


def test_knowledge_manager_gets_201_and_queued_task(client, api_session):
    response = upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(), doc_form())
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["version_no"] == 1
    assert data["task_status"] == "queued"

    task = api_session.scalar(select(KbInventoryTask).where(KbInventoryTask.id == data["task_id"]))
    assert task is not None
    assert task.status == "queued"
    assert task.task_kind == "kb_ingest"
    assert str(task.document_id) == data["document_id"]
    assert str(task.version_id) and task.version_no == 1


def test_operation_specialist_is_allowed(client):
    response = upload(client, HEADERS_OS, "handbook.pdf", minimal_pdf(), doc_form())
    assert response.status_code == 201


def test_operation_manager_is_allowed(client):
    response = upload(client, HEADERS_OM, "handbook.pdf", minimal_pdf(), doc_form())
    assert response.status_code == 201


def test_versions_endpoint_enforces_the_same_roles(client):
    doc = upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(), doc_form())
    document_id = doc.json()["data"]["document_id"]
    response = upload(client, HEADERS_FD, "v2.pdf", minimal_pdf(),
                      None, f"/api/kb/documents/{document_id}/versions")
    assert response.status_code == 403
