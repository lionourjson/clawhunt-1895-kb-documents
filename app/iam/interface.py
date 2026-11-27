"""IAM interface (dependency: S2-IAM owns identity, roles and data scope; this
order connects to it later).

Work order: only knowledge managers, operation specialists and operation
managers may upload.  The role list of the current user comes from S2-IAM —
this interface exposes exactly that; the stub in app/iam/stub.py stands in for
tests / smoke runs.
"""
from dataclasses import dataclass
from typing import Protocol

from app.identity import UserContext


@dataclass(frozen=True)
class RoleGrant:
    org_id: str
    site_id: str
    role: str


class IamClient(Protocol):
    def roles_for_user(self, user: UserContext) -> tuple[RoleGrant, ...]:
        """Role grants of the current user.  Unknown user -> empty tuple."""
        ...
