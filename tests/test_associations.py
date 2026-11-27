"""Tenant-scoped space/category/staff validation before document persistence."""
import pytest
from sqlalchemy import func, select

from app.models.business import KbDocument, KbDocumentVersion, KbInventoryTask
from app.kb.associations import CategoryRecord, SpaceRecord, StaffRecord
from tests.conftest import HEADERS_KM, ORG, SITE_EAST
from tests.files import minimal_pdf
from tests.helpers import doc_form, upload


@pytest.mark.parametrize(
    "field,invalid_id",
    [
        ("space_id", "space-missing"),
        ("category_id", "category-missing"),
        ("owner_staff_id", "staff-missing"),
    ],
)
def test_missing_referenced_object_is_rejected_before_any_write(
    client, api_session, audit_stub, field, invalid_id
):
    response = upload(
        client, HEADERS_KM, "handbook.pdf", minimal_pdf(), doc_form(**{field: invalid_id})
    )
    assert response.status_code == 400
    assert response.json()["code"] == 40000
    assert api_session.scalar(select(func.count()).select_from(KbDocument)) == 0
    assert api_session.scalar(select(func.count()).select_from(KbDocumentVersion)) == 0
    assert api_session.scalar(select(func.count()).select_from(KbInventoryTask)) == 0
    assert audit_stub.entries == []


@pytest.mark.parametrize("entity_kind", ["space", "category", "staff"])
@pytest.mark.parametrize("scope_field", ["org_id", "site_id"])
def test_referenced_object_must_match_current_org_and_site(
    client, association_stub, entity_kind, scope_field
):
    mapping = {
        "space": (association_stub.spaces, "space-1001", SpaceRecord),
        "category": (association_stub.categories, "cat-root-1001", CategoryRecord),
        "staff": (association_stub.staff, "staff-7001", StaffRecord),
    }
    records, key, record_type = mapping[entity_kind]
    original = records[key]
    changes = {scope_field: "other-tenant"}
    records[key] = record_type(**{**original.__dict__, **changes})

    response = upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(), doc_form())
    assert response.status_code == 400
    assert response.json()["code"] == 40000


@pytest.mark.parametrize("invalid_state", ["inactive", "missing_parent", "cycle", "wrong_space"])
def test_category_ancestor_chain_must_be_valid(client, association_stub, invalid_state):
    root = association_stub.categories["cat-root-1001"]
    if invalid_state == "inactive":
        association_stub.categories[root.entity_id] = CategoryRecord(
            **{**root.__dict__, "active": False}
        )
    elif invalid_state == "missing_parent":
        leaf = association_stub.categories["cat-2001"]
        association_stub.categories[leaf.entity_id] = CategoryRecord(
            **{**leaf.__dict__, "parent_id": "cat-deleted-ancestor"}
        )
    elif invalid_state == "cycle":
        association_stub.categories[root.entity_id] = CategoryRecord(
            **{**root.__dict__, "parent_id": "cat-2001"}
        )
    else:
        association_stub.categories[root.entity_id] = CategoryRecord(
            **{**root.__dict__, "space_id": "space-other"}
        )

    response = upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(), doc_form())
    assert response.status_code == 400
    assert response.json()["code"] == 40000


def test_valid_scoped_references_and_full_category_ancestry_are_accepted(client):
    response = upload(client, HEADERS_KM, "handbook.pdf", minimal_pdf(), doc_form())
    assert response.status_code == 201
