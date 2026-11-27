"""Business tables for order #1895 (knowledge document upload + new versions).

All tables inherit the unified base-class fields (AuditMixin: id UUID,
org_id, site_id, created_at, created_by, updated_at, deleted_at soft delete).
This order has NO money fields (README states it explicitly).

- kb_documents        the document's catalog row (title / space / category /
                      owner / audience / visibility / effective window) and the
                      latest version pointer;
- kb_document_versions one row per uploaded version (file name, size, sha256,
                      storage key); (document_id, version_no) is unique and
                      (document_id, sha256) is unique among non-deleted rows —
                      the work-order 409 rule at the database level;
- kb_inventory_tasks  the ingestion task created after every successful
                      upload, status starts at "queued".
"""
import uuid
from datetime import date

from sqlalchemy import BigInteger, Date, ForeignKey, Index, Integer, String, Uuid, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import AuditMixin, Base, new_uuid


class KbDocument(AuditMixin, Base):
    __tablename__ = "kb_documents"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(), primary_key=True, default=new_uuid)
    space_id: Mapped[str] = mapped_column(String(64), nullable=False)
    category_id: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    owner_staff_id: Mapped[str] = mapped_column(String(64), nullable=False)
    audience: Mapped[str] = mapped_column(String(32), nullable=False)
    visibility_roles: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    visibility_sites: Mapped[list] = mapped_column(JSONB, nullable=False, server_default=text("'[]'::jsonb"))
    effective_from: Mapped[date | None] = mapped_column(Date(), nullable=True)
    effective_to: Mapped[date | None] = mapped_column(Date(), nullable=True)
    latest_version_no: Mapped[int] = mapped_column(Integer, nullable=False, server_default=text("0"))
    latest_sha256: Mapped[str | None] = mapped_column(String(64), nullable=True)

    __table_args__ = (
        Index("ix_kb_documents_space_category", "org_id", "space_id", "category_id"),
    )


class KbDocumentVersion(AuditMixin, Base):
    __tablename__ = "kb_document_versions"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(), primary_key=True, default=new_uuid)
    document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(), ForeignKey("kb_documents.id"), nullable=False
    )
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    file_name: Mapped[str] = mapped_column(String(255), nullable=False)
    file_ext: Mapped[str] = mapped_column(String(16), nullable=False)
    content_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    sha256: Mapped[str] = mapped_column(String(64), nullable=False)
    storage_key: Mapped[str] = mapped_column(String(512), nullable=False)

    __table_args__ = (
        Index("uq_kb_versions_doc_no", "document_id", "version_no", unique=True),
        Index(
            "uq_kb_versions_doc_sha256",
            "document_id",
            "sha256",
            unique=True,
            postgresql_where=text("deleted_at IS NULL"),
        ),
    )


class KbInventoryTask(AuditMixin, Base):
    """入库任务（work order: 成功后创建入库任务，状态 queued）."""

    __tablename__ = "kb_inventory_tasks"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(), primary_key=True, default=new_uuid)
    document_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(), ForeignKey("kb_documents.id"), nullable=False
    )
    version_id: Mapped[uuid.UUID] = mapped_column(Uuid(), nullable=False)
    version_no: Mapped[int] = mapped_column(Integer, nullable=False)
    task_kind: Mapped[str] = mapped_column(String(32), nullable=False, server_default=text("'kb_ingest'"))
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default=text("'queued'"))
