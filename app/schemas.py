"""Request / response schema (deliverable: 请求与响应 schema).

The two upload endpoints take multipart form data (file + fields), so there is
no JSON request body to model — the field table lives in README.  These models
describe the JSON payloads inside the unified envelope (code/message/data/meta)
and the 409 duplicate payload.
"""
from datetime import date

from pydantic import BaseModel, Field


class FileSummary(BaseModel):
    file_name: str
    file_ext: str
    content_kind: str
    size_bytes: int
    sha256: str
    storage_key: str


class UploadCreated(BaseModel):
    """data of 201 for both endpoints (document creation adds the catalog fields)."""

    document_id: str
    version_no: int
    task_id: str
    task_status: str = "queued"
    storage_key: str
    file_name: str
    size_bytes: int
    content_kind: str
    sha256: str
    title: str | None = None
    space_id: str | None = None
    category_id: str | None = None
    owner_staff_id: str | None = None
    audience: str | None = None
    visibility_roles: list[str] = Field(default_factory=list)
    visibility_sites: list[str] = Field(default_factory=list)
    effective_from: date | None = None
    effective_to: date | None = None
    latest_version_no: int | None = None


class DuplicateVersion(BaseModel):
    """data of 409: sha256 already present in this document."""

    document_id: str
    existing_version_no: int
    sha256: str


class DocumentDetail(BaseModel):
    """data of GET /api/kb/documents/{document_id} (read surface for review)."""

    document_id: str
    space_id: str
    category_id: str
    title: str
    owner_staff_id: str
    audience: str
    visibility_roles: list[str]
    visibility_sites: list[str]
    effective_from: date | None
    effective_to: date | None
    latest_version_no: int
    latest_sha256: str | None
    versions: list[dict]
