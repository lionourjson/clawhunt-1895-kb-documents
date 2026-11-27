"""Initial migration for order #1895.

Tables (all with unified base-class fields; this order has no money fields):
- kb_documents        document catalog + latest version pointer;
- kb_document_versions one row per uploaded version; unique (document_id,
  version_no) and unique (document_id, sha256) among non-deleted rows;
- kb_inventory_tasks  ingestion task per upload, status starts "queued".

Revision ID: 0001
Revises:
Create Date: 2026-11-20
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def _audit_columns() -> list[sa.Column]:
    return [
        sa.Column("org_id", sa.String(length=64), nullable=False),
        sa.Column("site_id", sa.String(length=64), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_by", sa.String(length=64), nullable=True),
    ]


def upgrade() -> None:
    # --- kb_documents ---------------------------------------------------------
    op.create_table(
        "kb_documents",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("space_id", sa.String(length=64), nullable=False),
        sa.Column("category_id", sa.String(length=64), nullable=False),
        sa.Column("title", sa.String(length=200), nullable=False),
        sa.Column("owner_staff_id", sa.String(length=64), nullable=False),
        sa.Column("audience", sa.String(length=32), nullable=False),
        sa.Column("visibility_roles", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("visibility_sites", JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("effective_from", sa.Date(), nullable=True),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("latest_version_no", sa.Integer(), nullable=False, server_default=sa.text("0")),
        sa.Column("latest_sha256", sa.String(length=64), nullable=True),
        *_audit_columns(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_kb_documents_org_id", "kb_documents", ["org_id"])
    op.create_index("ix_kb_documents_site_id", "kb_documents", ["site_id"])
    op.create_index("ix_kb_documents_space_id", "kb_documents", ["space_id"])
    op.create_index("ix_kb_documents_category_id", "kb_documents", ["category_id"])
    op.create_index("ix_kb_documents_owner_staff_id", "kb_documents", ["owner_staff_id"])
    op.create_index(
        "ix_kb_documents_space_category", "kb_documents", ["org_id", "space_id", "category_id"]
    )

    # --- kb_document_versions --------------------------------------------------
    op.create_table(
        "kb_document_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "document_id",
            sa.Uuid(),
            sa.ForeignKey("kb_documents.id"),
            nullable=False,
        ),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("file_name", sa.String(length=255), nullable=False),
        sa.Column("file_ext", sa.String(length=16), nullable=False),
        sa.Column("content_kind", sa.String(length=16), nullable=False),
        sa.Column("size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("storage_key", sa.String(length=512), nullable=False),
        *_audit_columns(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_kb_document_versions_document_id", "kb_document_versions", ["document_id"])
    op.create_index("ix_kb_document_versions_sha256", "kb_document_versions", ["sha256"])
    op.create_index("ix_kb_document_versions_org_id", "kb_document_versions", ["org_id"])
    op.create_index("ix_kb_document_versions_site_id", "kb_document_versions", ["site_id"])
    op.create_index(
        "uq_kb_versions_doc_no", "kb_document_versions", ["document_id", "version_no"], unique=True
    )
    op.create_index(
        "uq_kb_versions_doc_sha256",
        "kb_document_versions",
        ["document_id", "sha256"],
        unique=True,
        postgresql_where=sa.text("deleted_at IS NULL"),
    )

    # --- kb_inventory_tasks -----------------------------------------------------
    op.create_table(
        "kb_inventory_tasks",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "document_id",
            sa.Uuid(),
            sa.ForeignKey("kb_documents.id"),
            nullable=False,
        ),
        sa.Column("version_id", sa.Uuid(), nullable=False),
        sa.Column("version_no", sa.Integer(), nullable=False),
        sa.Column("task_kind", sa.String(length=32), nullable=False, server_default=sa.text("'kb_ingest'")),
        sa.Column("status", sa.String(length=16), nullable=False, server_default=sa.text("'queued'")),
        *_audit_columns(),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_kb_inventory_tasks_document_id", "kb_inventory_tasks", ["document_id"])
    op.create_index("ix_kb_inventory_tasks_version_id", "kb_inventory_tasks", ["version_id"])
    op.create_index("ix_kb_inventory_tasks_org_id", "kb_inventory_tasks", ["org_id"])
    op.create_index("ix_kb_inventory_tasks_site_id", "kb_inventory_tasks", ["site_id"])


def downgrade() -> None:
    op.drop_index("ix_kb_inventory_tasks_site_id", table_name="kb_inventory_tasks")
    op.drop_index("ix_kb_inventory_tasks_org_id", table_name="kb_inventory_tasks")
    op.drop_index("ix_kb_inventory_tasks_version_id", table_name="kb_inventory_tasks")
    op.drop_index("ix_kb_inventory_tasks_document_id", table_name="kb_inventory_tasks")
    op.drop_table("kb_inventory_tasks")

    op.drop_index("uq_kb_versions_doc_sha256", table_name="kb_document_versions")
    op.drop_index("uq_kb_versions_doc_no", table_name="kb_document_versions")
    op.drop_index("ix_kb_document_versions_site_id", table_name="kb_document_versions")
    op.drop_index("ix_kb_document_versions_org_id", table_name="kb_document_versions")
    op.drop_index("ix_kb_document_versions_sha256", table_name="kb_document_versions")
    op.drop_index("ix_kb_document_versions_document_id", table_name="kb_document_versions")
    op.drop_table("kb_document_versions")

    op.drop_index("ix_kb_documents_space_category", table_name="kb_documents")
    op.drop_index("ix_kb_documents_owner_staff_id", table_name="kb_documents")
    op.drop_index("ix_kb_documents_category_id", table_name="kb_documents")
    op.drop_index("ix_kb_documents_space_id", table_name="kb_documents")
    op.drop_index("ix_kb_documents_site_id", table_name="kb_documents")
    op.drop_index("ix_kb_documents_org_id", table_name="kb_documents")
    op.drop_table("kb_documents")
