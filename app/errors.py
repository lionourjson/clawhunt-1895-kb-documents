"""Business error with HTTP status + unified envelope code.

Envelope convention (same as orders #1873 / #1887):

- AppError                      -> its own status_code / code (business rules)
- HTTPException(status)         -> HTTP status, code status*100 (404 -> 40400)
- RequestValidationError        -> HTTP 422, code 42200 (missing form fields etc.)

The HTTP status codes required by the work order are carried by AppError:
403 permission, 409 sha256 duplicate, 413 size, 415 content/extension mismatch.
"""
from dataclasses import dataclass


@dataclass
class AppError(Exception):
    """NOT frozen: exception objects get __traceback__ assigned while they
    propagate, which fails on frozen dataclasses."""

    status_code: int
    code: int
    message: str
    data: dict | None = None

    def __post_init__(self) -> None:
        super().__init__(self.message)


def bad_request(message: str) -> AppError:
    return AppError(status_code=400, code=40000, message=message)


def forbidden(message: str = "current user is not allowed to upload") -> AppError:
    return AppError(status_code=403, code=40300, message=message)


def not_found(message: str = "document not found") -> AppError:
    return AppError(status_code=404, code=40400, message=message)


def duplicate_content(document_id: str, existing_version_no: int, sha256: str) -> AppError:
    return AppError(
        status_code=409,
        code=40900,
        message="the same file already exists in this document",
        data={
            "document_id": document_id,
            "existing_version_no": existing_version_no,
            "sha256": sha256,
        },
    )


def payload_too_large(limit_mb: int) -> AppError:
    return AppError(
        status_code=413,
        code=41300,
        message=f"file exceeds KB_MAX_FILE_MB={limit_mb}",
        data={"limit_mb": limit_mb},
    )


def unsupported_type(detail: str) -> AppError:
    return AppError(status_code=415, code=41500, message=detail)
