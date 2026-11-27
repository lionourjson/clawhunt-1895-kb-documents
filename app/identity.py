"""Authenticated current-user identity passed through to CRM / IAM clients.

The ASGI authentication layer supplies this context after validating the
caller. Raw request headers are not themselves proof of identity.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class UserContext:
    user_id: str
    org_id: str
    site_id: str

    def as_dict(self) -> dict:
        return {"user_id": self.user_id, "org_id": self.org_id, "site_id": self.site_id}
