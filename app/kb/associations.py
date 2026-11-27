"""Tenant-scoped association lookup interface and deterministic test pile.

Replace AssociationStub with the S2 directory/catalog adapters when available.
"""
from dataclasses import dataclass
from typing import Protocol

from app.errors import bad_request
from app.identity import UserContext


@dataclass(frozen=True)
class ScopedEntity:
    entity_id: str
    org_id: str
    site_id: str
    active: bool = True


@dataclass(frozen=True)
class SpaceRecord(ScopedEntity):
    pass


@dataclass(frozen=True)
class CategoryRecord(ScopedEntity):
    space_id: str = ""
    parent_id: str | None = None


@dataclass(frozen=True)
class StaffRecord(ScopedEntity):
    pass


class AssociationClient(Protocol):
    def get_space(self, space_id: str) -> SpaceRecord | None: ...
    def get_category(self, category_id: str) -> CategoryRecord | None: ...
    def get_staff(self, staff_id: str) -> StaffRecord | None: ...


class AssociationStub:
    """In-memory catalog fixture; unknown IDs intentionally resolve to None."""

    def __init__(self) -> None:
        org, site = "org-demo", "site-east"
        self.spaces = {"space-1001": SpaceRecord("space-1001", org, site)}
        self.categories = {
            "cat-root-1001": CategoryRecord(
                "cat-root-1001", org, site, space_id="space-1001"
            ),
            "cat-parent-1001": CategoryRecord(
                "cat-parent-1001", org, site, space_id="space-1001", parent_id="cat-root-1001"
            ),
            "cat-2001": CategoryRecord(
                "cat-2001", org, site, space_id="space-1001", parent_id="cat-parent-1001"
            ),
        }
        self.staff = {"staff-7001": StaffRecord("staff-7001", org, site)}

    def get_space(self, space_id: str) -> SpaceRecord | None:
        return self.spaces.get(space_id)

    def get_category(self, category_id: str) -> CategoryRecord | None:
        return self.categories.get(category_id)

    def get_staff(self, staff_id: str) -> StaffRecord | None:
        return self.staff.get(staff_id)


def _check_scope(entity: ScopedEntity | None, label: str, user: UserContext) -> None:
    if entity is None or not entity.active:
        raise bad_request(f"{label} is missing or inactive")
    if entity.org_id != user.org_id or entity.site_id != user.site_id:
        raise bad_request(f"{label} is outside the current org/site")


def validate_document_associations(
    client: AssociationClient,
    user: UserContext,
    *,
    space_id: str,
    category_id: str,
    owner_staff_id: str,
) -> None:
    """Validate referenced records and every category ancestor before writes."""
    space = client.get_space(space_id.strip())
    _check_scope(space, "space", user)

    staff = client.get_staff(owner_staff_id.strip())
    _check_scope(staff, "owner staff", user)

    category = client.get_category(category_id.strip())
    visited: set[str] = set()
    while category is not None:
        current_id = category.entity_id
        if current_id in visited:
            raise bad_request("category ancestry contains a cycle")
        visited.add(current_id)
        _check_scope(category, "category", user)
        if category.space_id != space_id.strip():
            raise bad_request("category belongs to a different space")
        if category.parent_id is None:
            return
        parent_id = category.parent_id
        category = client.get_category(parent_id)
        if category is None:
            raise bad_request(f"category ancestor {parent_id} is missing")
    raise bad_request("category is missing")
