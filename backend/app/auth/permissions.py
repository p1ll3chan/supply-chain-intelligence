"""
Role-based access control.

Endpoints ask for a permission ("po.approve"), never for a role, so roles can change, or custom
roles be added later, without touching endpoint code. The role table below is the one place
that decides who may do what.
"""
from app.models.tenancy import Role


class Perm:
    ORG_VIEW = "org.view"
    ORG_MANAGE = "org.manage"              # name, country, currency, settings
    ORG_BILLING = "org.billing"
    ORG_DELETE = "org.delete"
    MEMBERS_VIEW = "members.view"
    MEMBERS_MANAGE = "members.manage"      # invite, change roles, remove
    AUDIT_VIEW = "audit.view"
    DATA_VIEW = "data.view"                # read business data
    BOM_MANAGE = "bom.manage"              # components, BOM import
    SUPPLIERS_MANAGE = "suppliers.manage"
    SOURCING_RUN = "sourcing.run"          # discovery, scoring, recommendations
    RFQ_MANAGE = "rfq.manage"
    PO_CREATE = "po.create"
    PO_APPROVE = "po.approve"
    INVENTORY_MANAGE = "inventory.manage"
    ROQ_MANAGE = "roq.manage"
    LOGISTICS_MANAGE = "logistics.manage"  # shipments, dispatch, tracking
    DOCUMENTS_MANAGE = "documents.manage"
    AI_USE = "ai.use"                      # reports, agent runs
    MESSAGES_SEND = "messages.send"        # approve and send supplier messages


ALL_PERMISSIONS = frozenset(v for k, v in vars(Perm).items() if not k.startswith("_"))

_READ = {Perm.ORG_VIEW, Perm.MEMBERS_VIEW, Perm.DATA_VIEW}

ROLE_PERMISSIONS: dict[str, frozenset[str]] = {
    Role.OWNER: ALL_PERMISSIONS,
    Role.ADMIN: ALL_PERMISSIONS - {Perm.ORG_BILLING, Perm.ORG_DELETE},
    Role.PROCUREMENT_MANAGER: frozenset(_READ | {
        Perm.BOM_MANAGE, Perm.SUPPLIERS_MANAGE, Perm.SOURCING_RUN, Perm.RFQ_MANAGE, Perm.PO_CREATE,
        Perm.PO_APPROVE, Perm.DOCUMENTS_MANAGE, Perm.AI_USE, Perm.MESSAGES_SEND}),
    Role.PROCUREMENT_OFFICER: frozenset(_READ | {
        Perm.SOURCING_RUN, Perm.RFQ_MANAGE, Perm.PO_CREATE, Perm.AI_USE}),
    Role.INVENTORY_MANAGER: frozenset(_READ | {
        Perm.BOM_MANAGE, Perm.INVENTORY_MANAGE, Perm.ROQ_MANAGE}),
    Role.LOGISTICS_MANAGER: frozenset(_READ | {Perm.LOGISTICS_MANAGE}),
    Role.VIEWER: frozenset(_READ),
}


def has_permission(role: str, permission: str) -> bool:
    return permission in ROLE_PERMISSIONS.get(role, frozenset())


def can_assign_role(actor_role: str, target_current_role: str | None, new_role: str) -> bool:
    """Only owners grant or take away ownership; admins manage everyone else."""
    if not has_permission(actor_role, Perm.MEMBERS_MANAGE):
        return False
    if Role.OWNER in (new_role, target_current_role):
        return actor_role == Role.OWNER
    return True
