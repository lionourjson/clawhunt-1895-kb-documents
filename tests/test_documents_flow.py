"""End-to-end flow of the two endpoints plus field persistence and error
envelopes (40000 / 40400 / 42200), soft-delete isolation, storage layout."""
from sqlalchemy import select

from app.models.base import utcnow
from app.models.business import KbDocument
from tests.files import minimal_pdf, minimal_png
from tests.helpers import doc_form, sha256, upload
from tests.conftest import HEADERS_KM


def test_create_then_get_detail_roundtrip(client):
    response = upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(), doc_form())
    assert response.status_code == 201
    created = response.json()["data"]
    assert created["latest_version_no"] == 1
    assert created["title"] == "Fictional onboarding handbook"
    assert created["space_id"] == "space-1001"
    assert created["audience"] == "all"

    detail = client.get(f"/api/kb/documents/{created['document_id']}", headers=HEADERS_KM)
    assert detail.status_code == 200
    got = detail.json()["data"]
    assert got["document_id"] == created["document_id"]
    assert got["category_id"] == "cat-2001"
    assert got["owner_staff_id"] == "staff-7001"
    assert got["visibility_roles"] == ["ops_specialist", "knowledge_manager"]
    assert got["visibility_sites"] == ["site-east"]
    assert got["effective_from"] == "2026-12-01"
    assert got["effective_to"] == "2027-12-31"
    assert got["latest_version_no"] == 1
    assert got["latest_sha256"] == sha256(minimal_pdf())
    assert [v["version_no"] for v in got["versions"]] == [1]
    assert got["versions"][0]["storage_key"] == created["storage_key"]


def test_new_version_increments_and_latest_pointer_moves(client):
    doc = upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(), doc_form())
    document_id = doc.json()["data"]["document_id"]
    v2 = upload(client, HEADERS_KM, "cover.png", minimal_png(),
                None, f"/api/kb/documents/{document_id}/versions")
    assert v2.status_code == 201
    assert v2.json()["data"]["version_no"] == 2
    assert v2.json()["data"]["sha256"] == sha256(minimal_png())

    got = client.get(f"/api/kb/documents/{document_id}", headers=HEADERS_KM).json()["data"]
    assert got["latest_version_no"] == 2
    assert got["latest_sha256"] == sha256(minimal_png())
    assert [v["version_no"] for v in got["versions"]] == [1, 2]


def test_storage_layout_matches_the_work_order_key(client, storage):
    doc = upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(), doc_form())
    data = doc.json()["data"]
    expected = f"kb/org-demo/{data['document_id']}/1/handbook.pdf"
    assert data["storage_key"] == expected
    assert storage.exists(expected)


def test_upload_with_traversal_filename_cleans_key_and_name(client, storage):
    """API-level companion of the AC5 unit tests."""
    response = upload(client, HEADERS_KM, "../../evil.pdf", minimal_pdf(), doc_form())
    assert response.status_code == 201, response.text
    data = response.json()["data"]
    assert data["file_name"] == "evil.pdf"
    assert data["storage_key"] == f"kb/org-demo/{data['document_id']}/1/evil.pdf"
    assert storage.exists(data["storage_key"])


def test_repeated_and_comma_separated_visibility_lists(client, api_session):
    r = upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(),
               doc_form(visibility_roles=["role-a", "role-b"],
                        visibility_sites=["site-a,site-b"]))
    assert r.status_code == 201
    document = api_session.scalar(
        select(KbDocument).where(KbDocument.id == r.json()["data"]["document_id"])
    )
    assert document.visibility_roles == ["role-a", "role-b"]
    assert document.visibility_sites == ["site-a", "site-b"]


def test_unknown_audience_is_40000(client):
    r = upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(), doc_form(audience="everyone"))
    assert r.status_code == 400
    assert r.json()["code"] == 40000


def test_effective_window_from_after_to_is_40000(client):
    r = upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(),
               doc_form(effective_from="2027-01-01", effective_to="2026-01-01"))
    assert r.status_code == 400
    assert r.json()["code"] == 40000


def test_bad_date_format_is_40000(client):
    r = upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(),
               doc_form(effective_from="01/12/2026"))
    assert r.status_code == 400
    assert r.json()["code"] == 40000


def test_missing_required_form_field_is_42200(client):
    form = doc_form()
    del form["title"]
    r = upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(), form)
    assert r.status_code == 422
    assert r.json()["code"] == 42200


def test_missing_file_is_42200(client):
    r = client.post("/api/kb/documents", data=doc_form(), headers=HEADERS_KM)
    assert r.status_code == 422
    assert r.json()["code"] == 42200


def test_missing_identity_headers_are_42200(client):
    r = client.post("/api/kb/documents",
                    data=doc_form(),
                    files={"file": ("handbook.pdf", minimal_pdf())})
    assert r.status_code == 422
    assert r.json()["code"] == 42200


def test_incomplete_identity_headers_are_42200(client):
    r = client.post(
        "/api/kb/documents",
        data=doc_form(),
        files={"file": ("handbook.pdf", minimal_pdf())},
        headers={"X-Org-Id": "org-demo"},
    )
    assert r.status_code == 422
    assert r.json()["code"] == 42200


def test_versions_on_unknown_document_is_40400(client):
    r = upload(client, HEADERS_KM, "v2.pdf", minimal_pdf(), None,
               "/api/kb/documents/00000000-0000-4000-8000-00000000dead/versions")
    assert r.status_code == 404
    assert r.json()["code"] == 40400


def test_versions_on_non_uuid_is_40000(client):
    r = upload(client, HEADERS_KM, "v2.pdf", minimal_pdf(), None,
               "/api/kb/documents/not-a-uuid/versions")
    assert r.status_code == 400
    assert r.json()["code"] == 40000


def test_versions_on_soft_deleted_document_is_40400(client, api_session):
    doc = upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(), doc_form())
    document_id = doc.json()["data"]["document_id"]
    row = api_session.scalar(select(KbDocument).where(KbDocument.id == document_id))
    row.deleted_at = utcnow()
    api_session.flush()

    r = upload(client, HEADERS_KM, "v2.pdf", minimal_pdf(), None,
               f"/api/kb/documents/{document_id}/versions")
    assert r.status_code == 404
    assert r.json()["code"] == 40400


def test_multi_version_storage_keys_per_version(client, storage):
    doc = upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(), doc_form())
    document_id = doc.json()["data"]["document_id"]
    upload(client, HEADERS_KM, "cover.png", minimal_png(),
           None, f"/api/kb/documents/{document_id}/versions")
    assert storage.exists(f"kb/org-demo/{document_id}/1/handbook.pdf")
    assert storage.exists(f"kb/org-demo/{document_id}/2/cover.png")
