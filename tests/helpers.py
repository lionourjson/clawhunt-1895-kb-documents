"""Shared helpers for the API tests: default multipart form + create helper."""
import hashlib


def doc_form(**overrides) -> dict:
    """Default multipart fields of POST /api/kb/documents (fictional values)."""
    form = {
        "space_id": "space-1001",
        "category_id": "cat-2001",
        "title": "Fictional onboarding handbook",
        "owner_staff_id": "staff-7001",
        "audience": "all",
        "visibility_roles": ["ops_specialist", "knowledge_manager"],
        "visibility_sites": ["site-east"],
        "effective_from": "2026-12-01",
        "effective_to": "2027-12-31",
    }
    form.update(overrides)
    return form


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def upload(client, headers, name: str, data: bytes, form: dict | None = None, url: str = "/api/kb/documents"):
    """POST one multipart upload; form=None is allowed for the versions URL."""
    kwargs = {"headers": headers, "files": {"file": (name, data)}}
    if form is not None:
        kwargs["data"] = form
    return client.post(url, **kwargs)
