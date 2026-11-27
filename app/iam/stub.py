"""IAM stub (pile): fictional role rows for the upload-permission check.

Fictional users (all invented for this order):
- user-km-001    : knowledge manager (知识管理员)      -> allowed to upload
- user-os-001    : operation specialist (运营专员)    -> allowed to upload
- user-om-001    : operation manager (运营主管)       -> allowed to upload
- user-fd-001    : front desk (前台)                  -> 403 (AC3)
- user-view-001  : member viewer (会员前台查看)       -> 403
All in org-demo / site-east unless stated otherwise.
"""
from app.identity import UserContext
from app.iam.interface import RoleGrant

GRANT_ROWS: tuple[dict, ...] = (
    {"user_id": "user-km-001", "org_id": "org-demo", "site_id": "site-east", "role": "knowledge_manager"},
    {"user_id": "user-os-001", "org_id": "org-demo", "site_id": "site-east", "role": "operation_specialist"},
    {"user_id": "user-om-001", "org_id": "org-demo", "site_id": "site-east", "role": "operation_manager"},
    {"user_id": "user-fd-001", "org_id": "org-demo", "site_id": "site-east", "role": "front_desk"},
    {"user_id": "user-view-001", "org_id": "org-demo", "site_id": "site-east", "role": "member_viewer"},
    # a knowledge manager of the west site, used by the smoke script
    {"user_id": "user-km-west-001", "org_id": "org-demo", "site_id": "site-west", "role": "knowledge_manager"},
)


class IamStub:
    """In-memory IAM pile implementing app.iam.interface.IamClient."""

    def __init__(self, grants: tuple[dict, ...] = GRANT_ROWS) -> None:
        self.grants = grants

    def roles_for_user(self, user: UserContext) -> tuple[RoleGrant, ...]:
        return tuple(
            RoleGrant(org_id=g["org_id"], site_id=g["site_id"], role=g["role"])
            for g in self.grants
            if g["user_id"] == user.user_id and g["org_id"] == user.org_id
        )
