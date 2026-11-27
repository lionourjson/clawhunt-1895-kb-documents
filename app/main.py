"""FastAPI application for order #1895: knowledge document upload + new
version endpoints with header-magic content detection, size limit, duplicate
detection, storage-key cleaning, upload-permission roles, ingestion task and
audit-log pile.

Identity comes from trusted authentication middleware in request.state; raw
caller-supplied identity headers are not trusted by default.

Envelope convention (same as orders #1873 / #1887):
- AppError(status, code)     -> HTTP status + its business code (403 -> 40300,
  409 -> 40900, 413 -> 41300, 415 -> 41500, 400 -> 40000, 404 -> 40400)
- HTTPException(status)      -> HTTP status, code status*100
- RequestValidationError     -> HTTP 422, code 42200
"""
import inspect
from uuid import UUID

from fastapi import Depends, FastAPI, Form, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import schemas
from app.audit.interface import AuditClient
from app.dependencies import (
    get_association_client,
    get_audit_client,
    get_iam_client,
    get_session,
    get_storage,
    get_user_context,
)
from app.errors import AppError, bad_request
from app.identity import UserContext
from app.iam.interface import IamClient
from app.kb.associations import AssociationClient
from app.kb import service
from app.models.business import KbDocument, KbDocumentVersion
from app.storage.interface import ObjectStorage

app = FastAPI(title="Member Space Platform · Knowledge document upload & versions (#1895)")


@app.middleware("http")
async def authorize_upload_before_body_parse(request: Request, call_next):
    """Reject known unauthorized uploaders before FastAPI parses multipart data."""
    path = request.url.path
    version_prefix = "/api/kb/documents/"
    is_upload = request.method == "POST" and (
        path == "/api/kb/documents"
        or (path.startswith(version_prefix) and path.endswith("/versions"))
    )
    if is_upload:
        user_provider = request.app.dependency_overrides.get(
            get_user_context, get_user_context
        )
        try:
            user = user_provider(request)
            if inspect.isawaitable(user):
                user = await user
        except HTTPException as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content=_envelope(
                    code=exc.status_code * 100, message=str(exc.detail)
                ),
            )

        iam_provider = request.app.dependency_overrides.get(
            get_iam_client, get_iam_client
        )
        iam = iam_provider()
        if inspect.isawaitable(iam):
            iam = await iam
        try:
            service.uploader_roles(iam, user)
        except AppError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content=_envelope(code=exc.code, message=exc.message, data=exc.data),
            )
    return await call_next(request)


def _envelope(code: int = 0, message: str = "ok", data=None, meta=None) -> dict:
    return {"code": code, "message": message, "data": data, "meta": meta}


@app.exception_handler(AppError)
async def app_error_handler(request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content=_envelope(code=exc.code, message=exc.message, data=exc.data),
    )


@app.exception_handler(HTTPException)
async def http_error_handler(request: Request, exc: HTTPException) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content=_envelope(code=exc.status_code * 100, message=str(exc.detail)),
    )


@app.exception_handler(RequestValidationError)
async def validation_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content=_envelope(code=42200, message="validation error", data={"errors": exc.errors()}),
    )


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True}


@app.post("/api/kb/documents", status_code=201)
def create_document(
    file: UploadFile,
    space_id: str = Form(..., min_length=1, max_length=64),
    category_id: str = Form(..., min_length=1, max_length=64),
    title: str = Form(..., min_length=1, max_length=200),
    owner_staff_id: str = Form(..., min_length=1, max_length=64),
    audience: str = Form(..., min_length=1, max_length=32),
    visibility_roles: list[str] = Form(default=[]),
    visibility_sites: list[str] = Form(default=[]),
    effective_from: str = Form(default=""),
    effective_to: str = Form(default=""),
    user: UserContext = Depends(get_user_context),
    iam: IamClient = Depends(get_iam_client),
    associations: AssociationClient = Depends(get_association_client),
    storage: ObjectStorage = Depends(get_storage),
    auditor: AuditClient = Depends(get_audit_client),
    db: Session = Depends(get_session),
) -> dict:
    """Work-order endpoint 1: POST /api/kb/documents (multipart)."""
    result, document = service.create_document(
        db, storage, auditor, iam, user, associations,
        file_name=file.filename or "",
        upload_file=file.file,
        space_id=space_id,
        category_id=category_id,
        title=title,
        owner_staff_id=owner_staff_id,
        audience=audience,
        visibility_roles=visibility_roles,
        visibility_sites=visibility_sites,
        effective_from=effective_from,
        effective_to=effective_to,
    )
    return _envelope(
        data=schemas.UploadCreated(
            document_id=result.document_id,
            version_no=result.version_no,
            task_id=result.task_id,
            task_status=result.task_status,
            storage_key=result.storage_key,
            file_name=result.file_name,
            size_bytes=result.size_bytes,
            content_kind=result.content_kind,
            sha256=result.sha256,
            title=document.title,
            space_id=document.space_id,
            category_id=document.category_id,
            owner_staff_id=document.owner_staff_id,
            audience=document.audience,
            visibility_roles=document.visibility_roles,
            visibility_sites=document.visibility_sites,
            effective_from=document.effective_from,
            effective_to=document.effective_to,
            latest_version_no=document.latest_version_no,
        ).model_dump(mode="json"),
        meta={"requested_by": user.user_id},
    )


@app.post("/api/kb/documents/{document_id}/versions", status_code=201)
def create_document_version(
    document_id: str,
    file: UploadFile,
    user: UserContext = Depends(get_user_context),
    iam: IamClient = Depends(get_iam_client),
    storage: ObjectStorage = Depends(get_storage),
    auditor: AuditClient = Depends(get_audit_client),
    db: Session = Depends(get_session),
) -> dict:
    """Work-order endpoint 2: POST /api/kb/documents/{id}/versions (multipart)."""
    try:
        UUID(document_id)
    except ValueError:
        raise bad_request("document_id must be a UUID")
    result = service.create_version(
        db, storage, auditor, iam, user, document_id,
        file_name=file.filename or "",
        upload_file=file.file,
    )
    return _envelope(
        data=schemas.UploadCreated(
            document_id=result.document_id,
            version_no=result.version_no,
            task_id=result.task_id,
            task_status=result.task_status,
            storage_key=result.storage_key,
            file_name=result.file_name,
            size_bytes=result.size_bytes,
            content_kind=result.content_kind,
            sha256=result.sha256,
        ).model_dump(mode="json"),
        meta={"requested_by": user.user_id},
    )


@app.get("/api/kb/documents/{document_id}")
def get_document(
    document_id: str,
    user: UserContext = Depends(get_user_context),
    db: Session = Depends(get_session),
) -> dict:
    """Read surface (stub): lets reviewers and the smoke script see what was
    persisted.  Real read permissions are an S2-IAM integration point."""
    document = db.scalar(
        select(KbDocument).where(
            KbDocument.org_id == user.org_id,
            KbDocument.id == document_id,
            KbDocument.deleted_at.is_(None),
        )
    )
    if document is None:
        raise HTTPException(status_code=404, detail="document not found")
    versions = db.scalars(
        select(KbDocumentVersion)
        .where(
            KbDocumentVersion.document_id == document.id,
            KbDocumentVersion.deleted_at.is_(None),
        )
        .order_by(KbDocumentVersion.version_no)
    ).all()
    return _envelope(
        data=schemas.DocumentDetail(
            document_id=str(document.id),
            space_id=document.space_id,
            category_id=document.category_id,
            title=document.title,
            owner_staff_id=document.owner_staff_id,
            audience=document.audience,
            visibility_roles=document.visibility_roles,
            visibility_sites=document.visibility_sites,
            effective_from=document.effective_from,
            effective_to=document.effective_to,
            latest_version_no=document.latest_version_no,
            latest_sha256=document.latest_sha256,
            versions=[
                {
                    "version_no": v.version_no,
                    "file_name": v.file_name,
                    "content_kind": v.content_kind,
                    "size_bytes": v.size_bytes,
                    "sha256": v.sha256,
                    "storage_key": v.storage_key,
                }
                for v in versions
            ],
        ).model_dump(mode="json"),
        meta={"requested_by": user.user_id},
    )
