"""Current-user identity passed through to CRM / IAM clients.

The identity comes from request headers (X-User-Id / X-Org-Id / X-Site-Id) so
the downstream CRM stub always receives *the current user's* identity, never a
service account.  All values are fictional in tests.
"""
from dataclasses import dataclass


@dataclass(frozen=True)
class UserContext:
    user_id: str
    org_id: str
    site_id: str

    def as_dict(self) -> dict:
        return {"user_id": self.user_id, "org_id": self.org_id, "site_id": self.site_id}
