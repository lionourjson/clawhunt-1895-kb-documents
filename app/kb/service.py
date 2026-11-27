"""Upload service: permission -> limits -> content type -> duplicate -> store.

Check order (each returns the work-order HTTP status):
1. upload permission (only knowledge_manager / operation_specialist /
   operation_manager)                              -> 403;
2. field validation (audience, effective window)   -> 400;
3. size limit from KB_MAX_FILE_MB (streamed read,
   oversize files are never fully buffered)        -> 413;
4. real content type by header + extension match   -> 415;
5. sha256 duplicate inside the same document       -> 409 (+ existing version no).

After a successful upload: one kb_document_versions row, latest pointer
updated, one kb_inventory_tasks row with status "queued", and one audit record
via the AuditClient pile (S2-AUDIT integration point).
"""
import hashlib
import tempfile
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date
from typing import BinaryIO, Iterator

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import config
from app.audit.interface import AuditClient
from app.errors import (
    bad_request,
    duplicate_content,
    forbidden,
    not_found,
    payload_too_large,
    unsupported_type,
)
from app.identity import UserContext
from app.iam.interface import IamClient
from app.kb.associations import AssociationClient, validate_document_associations
from app.kb.content_types import ALLOWED_EXTENSIONS, detect_kind_from_file, extension_of
from app.kb.filename import sanitize_filename, storage_key
from app.models.business import KbDocument, KbDocumentVersion, KbInventoryTask
from app.storage.interface import ObjectStorage

UPLOAD_ROLES: frozenset[str] = frozenset(
    {"knowledge_manager", "operation_specialist", "operation_manager"}
)
AUDIENCES: frozenset[str] = frozenset({"all", "staff", "member"})
INVENTORY_TASK_KIND = "kb_ingest"
INVENTORY_STATUS_QUEUED = "queued"
_CHUNK = 1024 * 1024


@dataclass(frozen=True)
class UploadResult:
    document_id: str
    version_no: int
    task_id: str
    task_status: str
    storage_key: str
    file_name: str
    size_bytes: int
    content_kind: str
    sha256: str


def uploader_roles(iam: IamClient, user: UserContext) -> set[str]:
    grants = iam.roles_for_user(user)
    roles = {g.role for g in grants}
    if not roles & UPLOAD_ROLES:
        raise forbidden()
    return roles


def _parse_optional_date(raw: str | None, field: str) -> date | None:
    if raw in (None, ""):
        return None
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        raise bad_request(f"{field} must be an ISO date (YYYY-MM-DD)")


def _parse_visibility(values: list[str] | None) -> list[str]:
    out: list[str] = []
    for raw in values or []:
        for part in raw.split(","):
            part = part.strip()
            if part and part not in out:
                out.append(part)
    return out


@contextmanager
def _stage_upload(handle: BinaryIO, limit_mb: int) -> Iterator[tuple[BinaryIO, int, str]]:
    """Read the multipart stream once into a bounded spool while hashing it."""
    limit_bytes = limit_mb * 1_000_000
    total = 0
    digest = hashlib.sha256()
    with tempfile.SpooledTemporaryFile(max_size=_CHUNK, mode="w+b") as staged:
        while True:
            # Read at most one byte beyond the remaining allowance so an
            # oversized upload is rejected without buffering a full extra chunk.
            read_size = min(_CHUNK, limit_bytes - total + 1)
            chunk = handle.read(read_size)
            if not chunk:
                break
            total += len(chunk)
            if total > limit_bytes:
                raise payload_too_large(limit_mb)
            staged.write(chunk)
            digest.update(chunk)
        staged.seek(0)
        yield staged, total, digest.hexdigest()


def _check_content(filename: str, handle: BinaryIO) -> tuple[str, str, str]:
    """Return (cleaned name, extension, content kind) or raise 415."""
    name = sanitize_filename(filename)
    ext = extension_of(name)
    if ext not in ALLOWED_EXTENSIONS:
        raise unsupported_type(
            f"extension {ext!r} is not one of {sorted(ALLOWED_EXTENSIONS)}"
        )
    kind = detect_kind_from_file(handle)
    if kind is None:
        raise unsupported_type(
            "content type could not be identified from the file header "
            "(allowed: pdf, docx, pptx, xlsx, html, png, jpg)"
        )
    if kind != ext:
        raise unsupported_type(
            f"extension {ext!r} does not match detected content type {kind!r}"
        )
    return name, ext, kind


def _file_summary(name: str, ext: str, kind: str, size: int, digest: str, key: str) -> dict:
    return {
        "file_name": name,
        "file_ext": ext,
        "content_kind": kind,
        "size_bytes": size,
        "sha256": digest,
        "storage_key": key,
    }


def _store_version(
    db: Session,
    storage: ObjectStorage,
    auditor: AuditClient,
    user: UserContext,
    document: KbDocument,
    source: BinaryIO,
    size_bytes: int,
    digest: str,
    name: str,
    ext: str,
    kind: str,
) -> UploadResult:
    key = ""
    storage_attempted = False
    audit_attempted = False
    version_no = document.latest_version_no + 1

    # Serialize all version allocations for a document.  The second request
    # refreshes the row after acquiring the lock, then sees the first digest.
    with db.begin_nested():
        locked_document = db.scalar(
            select(KbDocument)
            .where(KbDocument.id == document.id)
            .with_for_update()
        )
        if locked_document is None:
            raise not_found("document not found")
        db.refresh(document)

        dup = db.scalar(
            select(KbDocumentVersion)
            .where(
                KbDocumentVersion.document_id == document.id,
                KbDocumentVersion.sha256 == digest,
                KbDocumentVersion.deleted_at.is_(None),
            )
            .limit(1)
        )
        if dup is not None:
            raise duplicate_content(str(document.id), dup.version_no, digest)

        version_no = document.latest_version_no + 1
        key = storage_key(str(user.org_id), str(document.id), version_no, name)
        try:
            # Mark before calling: a timeout may happen after the remote side
            # persisted the object/event, so compensation must be idempotent.
            storage_attempted = True
            storage.put_stream(key, source)

            version = KbDocumentVersion(
                org_id=user.org_id,
                site_id=user.site_id,
                created_by=user.user_id,
                document_id=document.id,
                version_no=version_no,
                file_name=name,
                file_ext=ext,
                content_kind=kind,
                size_bytes=size_bytes,
                sha256=digest,
                storage_key=key,
            )
            db.add(version)
            db.flush()

            task = KbInventoryTask(
                org_id=user.org_id,
                site_id=user.site_id,
                created_by=user.user_id,
                document_id=document.id,
                version_id=version.id,
                version_no=version_no,
                task_kind=INVENTORY_TASK_KIND,
                status=INVENTORY_STATUS_QUEUED,
            )
            db.add(task)
            db.flush()

            document.latest_version_no = version_no
            document.latest_sha256 = digest

            audit_attempted = True
            auditor.record_upload(
                operator=user.user_id,
                document_id=str(document.id),
                version_no=version_no,
                file_summary=_file_summary(name, ext, kind, size_bytes, digest, key),
            )
        except Exception as failure:
            # Preserve the original failure and every compensation failure.
            compensation_errors: list[Exception] = []
            if audit_attempted:
                try:
                    auditor.delete_upload(str(document.id), version_no)
                except Exception as compensation_error:
                    compensation_errors.append(compensation_error)
            if storage_attempted:
                try:
                    storage.delete(key)
                except Exception as compensation_error:
                    compensation_errors.append(compensation_error)
            if compensation_errors:
                raise ExceptionGroup(
                    "upload failed and one or more compensations failed",
                    [failure, *compensation_errors],
                ) from failure
            raise

    return UploadResult(
        document_id=str(document.id),
        version_no=version_no,
        task_id=str(task.id),
        task_status=task.status,
        storage_key=key,
        file_name=name,
        size_bytes=size_bytes,
        content_kind=kind,
        sha256=digest,
    )


def create_document(
    db: Session,
    storage: ObjectStorage,
    auditor: AuditClient,
    iam: IamClient,
    user: UserContext,
    associations: AssociationClient,
    *,
    file_name: str,
    upload_file,
    space_id: str,
    category_id: str,
    title: str,
    owner_staff_id: str,
    audience: str,
    visibility_roles: list[str] | None,
    visibility_sites: list[str] | None,
    effective_from: str | None,
    effective_to: str | None,
) -> tuple[UploadResult, KbDocument]:
    uploader_roles(iam, user)

    audience = (audience or "").strip()
    if audience not in AUDIENCES:
        raise bad_request(f"audience must be one of {sorted(AUDIENCES)}")
    for field, value in (
        ("space_id", space_id),
        ("category_id", category_id),
        ("title", title),
        ("owner_staff_id", owner_staff_id),
    ):
        if not (value or "").strip():
            raise bad_request(f"{field} is required")
    if len(title.strip()) > 200:
        raise bad_request("title must be at most 200 characters")
    d_from = _parse_optional_date(effective_from, "effective_from")
    d_to = _parse_optional_date(effective_to, "effective_to")
    if d_from and d_to and d_from > d_to:
        raise bad_request("effective_from must not be after effective_to")

    validate_document_associations(
        associations,
        user,
        space_id=space_id,
        category_id=category_id,
        owner_staff_id=owner_staff_id,
    )

    limit_mb = config.kb_max_file_mb()
    with _stage_upload(upload_file, limit_mb) as (staged, size_bytes, digest):
        name, ext, kind = _check_content(file_name, staged)

        document = KbDocument(
            org_id=user.org_id,
            site_id=user.site_id,
            created_by=user.user_id,
            space_id=space_id.strip(),
            category_id=category_id.strip(),
            title=title.strip(),
            owner_staff_id=owner_staff_id.strip(),
            audience=audience,
            visibility_roles=_parse_visibility(visibility_roles),
            visibility_sites=_parse_visibility(visibility_sites),
            effective_from=d_from,
            effective_to=d_to,
            latest_version_no=0,
        )
        # Include the new document row in the savepoint too; storage/audit failure
        # must not leave an empty catalog entry behind.
        with db.begin_nested():
            db.add(document)
            db.flush()  # document.id is generated here — the storage key needs it
            result = _store_version(
                db, storage, auditor, user, document, staged,
                size_bytes, digest, name, ext, kind,
            )
        return result, document


def create_version(
    db: Session,
    storage: ObjectStorage,
    auditor: AuditClient,
    iam: IamClient,
    user: UserContext,
    document_id: str,
    *,
    file_name: str,
    upload_file,
) -> UploadResult:
    uploader_roles(iam, user)

    document = db.scalar(
        select(KbDocument).where(
            KbDocument.org_id == user.org_id,
            KbDocument.id == document_id,
            KbDocument.deleted_at.is_(None),
        )
    )
    if document is None:
        raise not_found("document not found")

    limit_mb = config.kb_max_file_mb()
    with _stage_upload(upload_file, limit_mb) as (staged, size_bytes, digest):
        name, ext, kind = _check_content(file_name, staged)
        return _store_version(
            db, storage, auditor, user, document, staged,
            size_bytes, digest, name, ext, kind,
        )
