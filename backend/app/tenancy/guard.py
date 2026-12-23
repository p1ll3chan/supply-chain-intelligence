"""
The gate in front of every business endpoint.

For each request it (1) authenticates the session, (2) resolves the active organization from a
verified membership, (3) checks the permission this route needs, and (4) scopes the request's
database session to that organization. Route handlers need no changes: FastAPI gives the
handler the same `get_db` session the guard scoped.

The required permission for each route lives in ROUTE_PERMISSIONS below, in one place.
GET routes default to `data.view`. A route that changes data and is missing from the table
is refused (fail closed), and a test checks that every route is listed.
"""
from fastapi import Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from app.auth import deps
from app.auth.permissions import Perm
from app.database.session import get_db
from app.tenancy import set_tenant

API_PREFIX = "/api/v1"
PUBLIC = "public"   # no session; the handler authenticates the caller itself (signed webhooks)

ROUTE_PERMISSIONS: dict[tuple[str, str], str] = {
    # Components / BOM
    ("POST", "/components/import"): Perm.BOM_MANAGE,
    ("PUT", "/components/{component_id}/inventory"): Perm.INVENTORY_MANAGE,
    # Plan and payments: owners and admins with billing rights; webhooks prove themselves by signature
    ("GET", "/billing"): Perm.ORG_VIEW,
    ("GET", "/billing/ai-usage"): Perm.ORG_VIEW,
    ("POST", "/billing/checkout"): Perm.ORG_BILLING,
    ("POST", "/billing/portal"): Perm.ORG_BILLING,
    ("POST", "/billing/webhooks/stripe"): PUBLIC,
    ("POST", "/billing/webhooks/razorpay"): PUBLIC,
    # Exchange rates feed every converted figure: organization admins only
    ("POST", "/exchange-rates"): Perm.ORG_MANAGE,
    ("DELETE", "/exchange-rates/{rate_id}"): Perm.ORG_MANAGE,
    # Your own notifications: any member may mark them read
    ("POST", "/notifications/{notification_id}/read"): Perm.DATA_VIEW,
    ("POST", "/notifications/read-all"): Perm.DATA_VIEW,
    # Sourcing and suppliers
    ("POST", "/components/{component_id}/discover-suppliers"): Perm.SOURCING_RUN,
    ("POST", "/sourcing/import"): Perm.SUPPLIERS_MANAGE,
    ("POST", "/sourcing/components/{component_id}/discover"): Perm.SOURCING_RUN,
    ("POST", "/components/{component_id}/score-suppliers"): Perm.SOURCING_RUN,
    # Buyer profiles (procurement preferences)
    ("POST", "/buyers"): Perm.SUPPLIERS_MANAGE,
    ("PATCH", "/buyers/{buyer_id}"): Perm.SUPPLIERS_MANAGE,
    # RFQs
    ("POST", "/rfqs"): Perm.RFQ_MANAGE,
    ("POST", "/rfqs/{rfq_id}/send"): Perm.RFQ_MANAGE,
    ("POST", "/rfqs/{rfq_id}/response"): Perm.RFQ_MANAGE,
    # Supplier documents and AI intelligence
    ("POST", "/suppliers/documents"): Perm.DOCUMENTS_MANAGE,
    ("POST", "/suppliers/{supplier_id}/search"): Perm.DATA_VIEW,
    ("POST", "/suppliers/{supplier_id}/query"): Perm.AI_USE,
    # Purchase orders. Status changes include approval, so they need po.approve.
    ("POST", "/purchase-orders"): Perm.PO_CREATE,
    ("DELETE", "/purchase-orders/{po_id}"): Perm.PO_CREATE,
    ("PATCH", "/purchase-orders/{po_id}/status"): Perm.PO_APPROVE,
    # Paperwork and supplier messages (drafts; sending needs messages.send)
    ("POST", "/paperwork"): Perm.RFQ_MANAGE,
    ("PATCH", "/paperwork/{doc_id}/status"): Perm.RFQ_MANAGE,
    ("POST", "/messages/inbound"): Perm.RFQ_MANAGE,
    ("POST", "/messages/{message_id}/approve"): Perm.MESSAGES_SEND,
    ("POST", "/messages/{message_id}/send"): Perm.MESSAGES_SEND,
    # AI agent (each tool is checked again against the member's permissions)
    ("POST", "/agent/runs"): Perm.AI_USE,
    # Arrival prediction. The models are shared and trained on synthetic data, so retraining
    # affects every organization: owners and admins only.
    ("POST", "/ml/train"): Perm.ORG_MANAGE,
    # Delivery events, tracking and Fleetbase
    ("POST", "/purchase-orders/{po_id}/events"): Perm.LOGISTICS_MANAGE,
    ("POST", "/purchase-orders/{po_id}/shipment"): Perm.LOGISTICS_MANAGE,
    ("POST", "/shipments/{shipment_id}/pings"): Perm.LOGISTICS_MANAGE,
    ("POST", "/integrations/fleetbase/drivers"): Perm.LOGISTICS_MANAGE,
    ("POST", "/purchase-orders/{po_id}/fleetbase-order"): Perm.LOGISTICS_MANAGE,
    ("POST", "/purchase-orders/{po_id}/fleetbase-sync"): Perm.LOGISTICS_MANAGE,
    ("POST", "/purchase-orders/{po_id}/fleetbase-dispatch"): Perm.LOGISTICS_MANAGE,
    ("POST", "/purchase-orders/{po_id}/fleetbase-complete"): Perm.LOGISTICS_MANAGE,
    ("POST", "/purchase-orders/{po_id}/fleetbase-fail"): Perm.LOGISTICS_MANAGE,
    ("POST", "/integrations/fleetbase/webhook"): PUBLIC,
}


def required_permission(method: str, path: str) -> str | None:
    key = (method.upper(), path[len(API_PREFIX):] if path.startswith(API_PREFIX) else path)
    if key in ROUTE_PERMISSIONS:
        return ROUTE_PERMISSIONS[key]
    if key[0] == "GET":
        return Perm.DATA_VIEW
    return None


def tenant_guard(request: Request, db: Session = Depends(get_db)) -> None:
    route = request.scope.get("route")
    path = getattr(route, "path", request.url.path)
    permission = required_permission(request.method, path)
    if permission == PUBLIC:
        return
    session = deps.current_session(request, db)
    user = deps.current_user(session, db)
    ctx = deps.current_org(session, user, db)
    if permission is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "This action has no permission rule yet.")
    if not ctx.can(permission):
        raise HTTPException(status.HTTP_403_FORBIDDEN, f"Your role ({ctx.role}) does not allow this.")
    request.state.org = ctx
    # Plain ids for code that runs after the session closes (request logging): ORM objects
    # expired by a commit can't be reloaded then
    request.state.organization_id, request.state.user_id = ctx.organization.id, user.id
    set_tenant(db, ctx.organization.id)
