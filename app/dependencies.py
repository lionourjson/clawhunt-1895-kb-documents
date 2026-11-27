"""Wiring of the dependency piles.

The service only knows the *interfaces* (app/storage/interface.py ObjectStorage,
app/audit/interface.py AuditClient, app/iam/interface.py IamClient).  This
module binds the piles:
- storage  -> LocalDiskStorage under KB_STORAGE_DIR (real customer object
  storage comes with S2-INFRA — swap get_storage here);
- audit    -> AuditStub (real audit log comes with S2-AUDIT — swap
  get_audit_client here);
- iam      -> IamStub (real identity/roles come with S2-IAM — swap
  get_iam_client here).

The service functions and the tests stay unchanged when the real clients land.
"""
from collections.abc import Generator

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.audit.interface import AuditClient
from app.audit.stub import AuditStub
from app.config import STORAGE_DIR
from app.kb.associations import AssociationClient, AssociationStub
from app.db import get_db
from app.iam.interface import IamClient
from app.iam.stub import IamStub
from app.identity import UserContext
from app.storage.interface import ObjectStorage
from app.storage.local import LocalDiskStorage

_iam_singleton = IamStub()
_audit_singleton = AuditStub()
_association_singleton = AssociationStub()


def get_iam_client() -> IamClient:
    """Swap for the real S2-IAM client here."""
    return _iam_singleton


def get_audit_client() -> AuditClient:
    """Swap for the real S2-AUDIT client here."""
    return _audit_singleton


def get_association_client() -> AssociationClient:
    """Swap for real S2 space, category and staff directory adapters here."""
    return _association_singleton


def get_storage() -> ObjectStorage:
    """Swap for the customer's object-storage client (S2-INFRA) here.

    Every request gets the same configured root; tests override this with a
    per-test temporary directory."""
    return LocalDiskStorage(STORAGE_DIR)


def get_user_context(
    x_org_id: str = Header(..., min_length=1, max_length=64),
    x_site_id: str = Header(default="site-global", max_length=64),
    x_user_id: str = Header(..., min_length=1, max_length=64),
) -> UserContext:
    """Current-user identity from request headers; forwarded to IAM as-is."""
    return UserContext(user_id=x_user_id, org_id=x_org_id, site_id=x_site_id)


def get_session() -> Generator[Session, None, None]:
    """Same session lifecycle as get_db, named separately for clarity."""
    yield from get_db()
