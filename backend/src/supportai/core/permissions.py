"""Roles and permissions for staff members of an organization.

Customer access (portal and widget) is ownership-based and added with the customer portal.
"""

from __future__ import annotations

from enum import StrEnum


class StaffRole(StrEnum):
    OWNER = "OWNER"
    ADMIN = "ADMIN"
    AGENT = "AGENT"


class Permission(StrEnum):
    ORG_READ = "org:read"
    ORG_MANAGE = "org:manage"
    MEMBERS_READ = "members:read"
    MEMBERS_INVITE = "members:invite"
    MEMBERS_MANAGE = "members:manage"
    AUDIT_READ = "audit:read"
    TICKETS_READ = "tickets:read"
    TICKETS_WRITE = "tickets:write"
    CUSTOMERS_READ = "customers:read"
    CUSTOMERS_WRITE = "customers:write"
    KNOWLEDGE_READ = "knowledge:read"
    KNOWLEDGE_WRITE = "knowledge:write"


_AGENT = frozenset(
    {
        Permission.ORG_READ,
        Permission.MEMBERS_READ,
        Permission.TICKETS_READ,
        Permission.TICKETS_WRITE,
        Permission.CUSTOMERS_READ,
        Permission.CUSTOMERS_WRITE,
        Permission.KNOWLEDGE_READ,
    }
)
_ADMIN = _AGENT | {
    Permission.ORG_MANAGE,
    Permission.MEMBERS_INVITE,
    Permission.MEMBERS_MANAGE,
    Permission.AUDIT_READ,
    Permission.KNOWLEDGE_WRITE,
}
_OWNER = _ADMIN

ROLE_PERMISSIONS: dict[StaffRole, frozenset[Permission]] = {
    StaffRole.OWNER: frozenset(_OWNER),
    StaffRole.ADMIN: frozenset(_ADMIN),
    StaffRole.AGENT: _AGENT,
}

# Roles a member with the given role may grant (through invitations or role changes).
GRANTABLE_ROLES: dict[StaffRole, frozenset[StaffRole]] = {
    StaffRole.OWNER: frozenset({StaffRole.ADMIN, StaffRole.AGENT}),
    StaffRole.ADMIN: frozenset({StaffRole.ADMIN, StaffRole.AGENT}),
    StaffRole.AGENT: frozenset(),
}


def permissions_for(role: StaffRole) -> frozenset[Permission]:
    return ROLE_PERMISSIONS[role]
