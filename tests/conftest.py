"""pytest fixtures: real PostgreSQL 16 (never SQLite).

- test database APP_DATABASE_TEST_URL (default
  postgresql+psycopg://postgres@127.0.0.1:5432/kb_docs_test) is created via
  APP_DATABASE_ADMIN_URL when missing;
- each test runs inside a transaction that is rolled back afterwards;
- dependency_overrides swap get_db/get_session for the test session, bind a
  fresh IAM stub / audit stub, and point the storage pile at a per-test
  temporary directory (nothing is written into the repository tree);
- ``api_session`` is the *same* session the API uses, so tests can assert
  database state directly.
"""
import os
from collections.abc import Generator

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app import db as app_db
from app import dependencies as app_deps
from app.audit.stub import AuditStub
from app.config import DATABASE_ADMIN_URL
from app.iam.stub import IamStub
from app.identity import UserContext
from app.kb.associations import AssociationStub
from app.models.base import Base
from app.models.business import KbDocument, KbDocumentVersion, KbInventoryTask  # noqa: F401
from app.storage.local import LocalDiskStorage

TEST_DB_URL = os.environ.get(
    "APP_DATABASE_TEST_URL",
    "postgresql+psycopg://postgres@127.0.0.1:5432/kb_docs_test",
)

ORG = "org-demo"
SITE_EAST = "site-east"


def _ensure_test_db(admin_url: str, test_url: str) -> None:
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    dbname = test_url.rsplit("/", 1)[1]
    with admin.connect() as conn:
        exists = conn.execute(
            text("select 1 from pg_database where datname = :d"), {"d": dbname}
        ).scalar()
        if not exists:
            conn.execute(text(f'create database "{dbname}"'))
    admin.dispose()


@pytest.fixture(scope="session")
def pg_engine() -> Generator[Engine, None, None]:
    _ensure_test_db(DATABASE_ADMIN_URL, TEST_DB_URL)
    engine = create_engine(TEST_DB_URL, future=True)
    Base.metadata.create_all(engine)
    yield engine
    engine.dispose()


@pytest.fixture()
def api_session(pg_engine: Engine) -> Generator[Session, None, None]:
    """The session the API layer runs on for this test (rolled back after)."""
    maker = sessionmaker(bind=pg_engine, autoflush=False, expire_on_commit=False, future=True)
    conn = pg_engine.connect()
    trans = conn.begin()
    session = maker(bind=conn)
    yield session
    session.close()
    trans.rollback()
    conn.close()


@pytest.fixture()
def iam_stub() -> IamStub:
    return IamStub()


@pytest.fixture()
def audit_stub() -> AuditStub:
    return AuditStub()


@pytest.fixture()
def association_stub() -> AssociationStub:
    return AssociationStub()


@pytest.fixture()
def storage(tmp_path) -> LocalDiskStorage:
    """Per-test storage root — uploads never touch the repository tree."""
    return LocalDiskStorage(str(tmp_path / "object-storage"))


@pytest.fixture()
def client(
    pg_engine: Engine,
    api_session: Session,
    iam_stub: IamStub,
    audit_stub: AuditStub,
    association_stub: AssociationStub,
    storage: LocalDiskStorage,
) -> Generator[object, None, None]:
    def override_get_db():
        # Join the outer transaction for the whole test: no per-request
        # commit / rollback here (learned from order #1887 — handled business
        # errors must not roll the seed away, and nothing a test writes can
        # leak past the teardown rollback).
        yield api_session

    from fastapi.testclient import TestClient

    from app.main import app

    app.dependency_overrides[app_db.get_db] = override_get_db
    app.dependency_overrides[app_deps.get_session] = override_get_db
    from fastapi import Request

    def test_user_context(request: Request):
        org_id = request.headers.get("x-org-id")
        user_id = request.headers.get("x-user-id")
        if not org_id or not user_id:
            from fastapi import HTTPException
            raise HTTPException(status_code=422, detail="authenticated identity is required")
        return UserContext(
            user_id=user_id,
            org_id=org_id,
            site_id=request.headers.get("x-site-id", "site-global"),
        )

    app.dependency_overrides[app_deps.get_user_context] = test_user_context
    app.dependency_overrides[app_deps.get_iam_client] = lambda: iam_stub
    app.dependency_overrides[app_deps.get_association_client] = lambda: association_stub
    app.dependency_overrides[app_deps.get_audit_client] = lambda: audit_stub
    app.dependency_overrides[app_deps.get_storage] = lambda: storage
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


# fictional users (all invented for this order; roles in app/iam/stub.py)
KM = "user-km-001"        # knowledge_manager   -> allowed
OS = "user-os-001"        # operation_specialist -> allowed
OM = "user-om-001"        # operation_manager    -> allowed
FD = "user-fd-001"        # front_desk           -> 403 (AC3)
VIEW = "user-view-001"    # member_viewer        -> 403

HEADERS_KM = {"X-Org-Id": ORG, "X-Site-Id": SITE_EAST, "X-User-Id": KM}
HEADERS_OS = {"X-Org-Id": ORG, "X-Site-Id": SITE_EAST, "X-User-Id": OS}
HEADERS_OM = {"X-Org-Id": ORG, "X-Site-Id": SITE_EAST, "X-User-Id": OM}
HEADERS_FD = {"X-Org-Id": ORG, "X-Site-Id": SITE_EAST, "X-User-Id": FD}
HEADERS_VIEW = {"X-Org-Id": ORG, "X-Site-Id": SITE_EAST, "X-User-Id": VIEW}
HEADERS_UNKNOWN = {"X-Org-Id": ORG, "X-Site-Id": SITE_EAST, "X-User-Id": "user-nobody-999"}

USER_KM = UserContext(user_id=KM, org_id=ORG, site_id=SITE_EAST)
