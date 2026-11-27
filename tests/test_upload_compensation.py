"""Concurrent duplicate responses and compensation for uncertain dependencies."""
import os
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from uuid import UUID

import pytest
from fastapi import Request
from fastapi.testclient import TestClient
from sqlalchemy import delete, func, select
from sqlalchemy.orm import sessionmaker

from app import dependencies as app_deps
from app.audit.stub import AuditStub
from app.iam.stub import IamStub
from app.identity import UserContext
from app.main import app
from app.models.business import KbDocument, KbDocumentVersion, KbInventoryTask
from app.storage.local import LocalDiskStorage
from tests.conftest import HEADERS_KM
from tests.files import minimal_pdf, minimal_png
from tests.helpers import doc_form, upload


def _counts(session):
    return (
        session.scalar(select(func.count()).select_from(KbDocument)),
        session.scalar(select(func.count()).select_from(KbDocumentVersion)),
        session.scalar(select(func.count()).select_from(KbInventoryTask)),
    )


def test_storage_timeout_after_write_rolls_back_new_document(client, api_session, storage, monkeypatch):
    before = _counts(api_session)
    original_put = storage.put_stream

    def write_then_timeout(key, source):
        original_put(key, source)
        raise TimeoutError("simulated storage timeout after persistence")

    monkeypatch.setattr(storage, "put_stream", write_then_timeout)
    with pytest.raises(TimeoutError, match="simulated storage timeout"):
        upload(client, HEADERS_KM, "storage-timeout.pdf", minimal_pdf(), doc_form())

    assert _counts(api_session) == before
    # The service removes the object even when put raised after writing it.
    assert not any(files for _, _, files in os.walk(storage.root_dir))


def test_storage_compensation_failure_preserves_both_errors(client, storage, monkeypatch):
    original_put = storage.put_stream

    def fail_after_persist(key, source):
        original_put(key, source)
        raise TimeoutError("primary storage timeout")

    def fail_delete(key):
        raise OSError("compensation delete failed")

    monkeypatch.setattr(storage, "put_stream", fail_after_persist)
    monkeypatch.setattr(storage, "delete", fail_delete)
    with pytest.raises(ExceptionGroup) as caught:
        upload(client, HEADERS_KM, "both-fail.pdf", minimal_pdf(), doc_form())

    assert len(caught.value.exceptions) == 2
    assert isinstance(caught.value.exceptions[0], TimeoutError)
    assert isinstance(caught.value.exceptions[1], OSError)


def test_audit_timeout_after_record_compensates_storage_and_database(client, api_session, storage, audit_stub, monkeypatch):
    before = _counts(api_session)
    original_record = audit_stub.record_upload

    def record_then_timeout(**kwargs):
        original_record(**kwargs)
        raise TimeoutError("simulated audit timeout after persistence")

    monkeypatch.setattr(audit_stub, "record_upload", record_then_timeout)
    with pytest.raises(TimeoutError, match="simulated audit timeout"):
        upload(client, HEADERS_KM, "audit-timeout.pdf", minimal_pdf(), doc_form())

    assert _counts(api_session) == before
    assert audit_stub.entries == []
    assert not any(files for _, _, files in os.walk(storage.root_dir))


def test_audit_timeout_on_new_version_preserves_previous_version(client, api_session, storage, audit_stub, monkeypatch):
    created = upload(client, HEADERS_KM, "original.pdf", minimal_pdf(), doc_form())
    document_id = created.json()["data"]["document_id"]
    before = _counts(api_session)
    original_record = audit_stub.record_upload

    def record_then_timeout(**kwargs):
        original_record(**kwargs)
        raise TimeoutError("simulated audit timeout after persistence")

    monkeypatch.setattr(audit_stub, "record_upload", record_then_timeout)
    with pytest.raises(TimeoutError, match="simulated audit timeout"):
        upload(client, HEADERS_KM, "new.png", minimal_png(), None,
               f"/api/kb/documents/{document_id}/versions")

    assert _counts(api_session) == before
    assert len(audit_stub.entries) == 1
    assert api_session.get(KbDocument, UUID(document_id)).latest_version_no == 1
    assert storage.exists(f"kb/org-demo/{document_id}/1/original.pdf")
    assert not storage.exists(f"kb/org-demo/{document_id}/2/new.png")


def test_concurrent_duplicate_versions_return_one_201_and_one_409(pg_engine, tmp_path):
    """Exercise both HTTP responses using separate PostgreSQL sessions."""
    maker = sessionmaker(bind=pg_engine, autoflush=False, expire_on_commit=False, future=True)
    storage = LocalDiskStorage(str(tmp_path / "concurrent-storage"))
    audit_stub = AuditStub()
    iam_stub = IamStub()

    def request_session():
        session = maker()
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()

    def test_user_context(request: Request):
        return UserContext(
            user_id=request.headers["x-user-id"],
            org_id=request.headers["x-org-id"],
            site_id=request.headers.get("x-site-id", "site-global"),
        )

    app.dependency_overrides[app_deps.get_user_context] = test_user_context
    app.dependency_overrides[app_deps.get_session] = request_session
    app.dependency_overrides[app_deps.get_storage] = lambda: storage
    app.dependency_overrides[app_deps.get_audit_client] = lambda: audit_stub
    app.dependency_overrides[app_deps.get_iam_client] = lambda: iam_stub
    document_id = None
    try:
        with TestClient(app) as http:
            initial = upload(http, HEADERS_KM, "first.pdf", minimal_pdf(), doc_form())
            assert initial.status_code == 201, initial.text
            document_id = initial.json()["data"]["document_id"]
            barrier = Barrier(2)

            def competing_upload():
                barrier.wait(timeout=5)
                return upload(http, HEADERS_KM, "same.png", minimal_png(), None,
                              f"/api/kb/documents/{document_id}/versions")

            with ThreadPoolExecutor(max_workers=2) as pool:
                responses = list(pool.map(lambda _: competing_upload(), range(2)))

            assert sorted(response.status_code for response in responses) == [201, 409]
            conflict = next(response for response in responses if response.status_code == 409)
            assert conflict.json()["data"]["existing_version_no"] == 2
            with maker() as check:
                versions = check.scalars(select(KbDocumentVersion).where(
                    KbDocumentVersion.document_id == document_id
                )).all()
                tasks = check.scalars(select(KbInventoryTask).where(
                    KbInventoryTask.document_id == document_id
                )).all()
                assert [row.version_no for row in versions] == [1, 2]
                assert [row.version_no for row in tasks] == [1, 2]
            assert len(audit_stub.entries) == 2
            assert storage.exists(f"kb/org-demo/{document_id}/2/same.png")
    finally:
        with maker.begin() as cleanup:
            if document_id is not None:
                doc_uuid = UUID(document_id)
                cleanup.execute(delete(KbInventoryTask).where(KbInventoryTask.document_id == doc_uuid))
                cleanup.execute(delete(KbDocumentVersion).where(KbDocumentVersion.document_id == doc_uuid))
                cleanup.execute(delete(KbDocument).where(KbDocument.id == doc_uuid))
        app.dependency_overrides.clear()
