"""Audit-log stub (pile): records upload events in memory so tests can assert
on them (AC4: "Write an audit record for every successful upload").

Each entry carries exactly what the work order requires: operator, document,
version, file summary (file name / size / sha256 / content kind / storage key).
"""
class AuditStub:
    def __init__(self) -> None:
        self.entries: list[dict] = []

    def record_upload(
        self,
        operator: str,
        document_id: str,
        version_no: int,
        file_summary: dict,
    ) -> None:
        self.entries.append(
            {
                "action": "kb.document.upload",
                "operator": operator,
                "document_id": document_id,
                "version_no": version_no,
                "file_summary": dict(file_summary),
            }
        )

    def delete_upload(self, document_id: str, version_no: int) -> None:
        """Idempotently remove a possibly persisted upload audit entry."""
        self.entries[:] = [
            entry for entry in self.entries
            if not (
                entry["document_id"] == document_id
                and entry["version_no"] == version_no
            )
        ]

    def reset(self) -> None:
        self.entries.clear()
