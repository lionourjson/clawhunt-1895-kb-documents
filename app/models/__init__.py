"""Model registry: importing this module registers every table on Base.metadata
(so Alembic autogenerate / create_all see them all)."""
from app.models.base import Base  # noqa: F401
from app.models.business import KbDocument, KbDocumentVersion, KbInventoryTask  # noqa: F401

__all__ = ["Base", "KbDocument", "KbDocumentVersion", "KbInventoryTask"]
