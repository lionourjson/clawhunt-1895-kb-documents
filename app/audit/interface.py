"""Audit-log interface (dependency: S2-AUDIT owns the central audit log; this
order connects to it later).

Work order: every successful upload writes an audit record with the operator,
the document, the version, and a file summary.  The service calls this
interface; the S2-AUDIT client replaces the stub in app/dependencies.py.
"""
from typing import Protocol


class AuditClient(Protocol):
    def record_upload(
        self,
        operator: str,
        document_id: str,
        version_no: int,
        file_summary: dict,
    ) -> None:
        """Write one audit record for one successful upload."""
        ...

    def delete_upload(self, document_id: str, version_no: int) -> None:
        """Compensate an upload attempt, including an uncertain timed-out write.

        Implementations must be idempotent and remove the record identified by
        the document/version pair if it was persisted.
        """
        ...
