"""Object-storage adapter interface (dependency: S2-INFRA provisions the
customer's object storage; this order connects to it later).

The work order says the file is written to the customer's object storage with
key ``kb/{org_id}/{document_id}/{version_no}/{filename}`` (filename cleaned of
path traversal).  The storage itself is not part of this order — the adapter
below is the interface the real client must satisfy, bound in
app/dependencies.py (swap the factory function, keep the service unchanged).
"""
from typing import Protocol


class ObjectStorage(Protocol):
    def put(self, key: str, data: bytes) -> str:
        """Store ``data`` under ``key``; return the storage key (or URI)."""
        ...

    def exists(self, key: str) -> bool:
        """Whether the key has been written (used by tests / smoke checks)."""
        ...

    def delete(self, key: str) -> None:
        """Delete a possibly written object; must be safe if it is absent."""
        ...
