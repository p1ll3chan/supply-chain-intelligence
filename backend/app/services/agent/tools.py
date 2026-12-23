"""
Tools the procurement agent can call. Each takes (db, **args) and returns JSON-safe data.
Tools only read data or create drafts; nothing here sends, signs or pays.
"""
from typing import Any, Callable, Dict, List

from sqlalchemy.orm import Session

from app.models.buyer import BuyerProfile
from app.models.procurement_document import DocumentType
from app.services import ai_providers
from app.services.agent.messaging import draft_message
from app.services.automation.adapter import MockN8nAdapter
from app.services.disruption import assess_disruption
from app.services.paperwork import generate_document
from app.services.recommendation import recommend_suppliers
from app.services.rfq_service import RFQService
from app.services.sourcing.service import SourcingService
from app.services.tracking import tracking_summary
from app.models.shipment import Shipment


def t_discover_suppliers(db: Session, component_id: int, state: str | None = None) -> Dict[str, Any]:
    result = SourcingService().discover_for_component(db, component_id, state=state)
    return {"suppliers_found": len(result["links"]),
            "suppliers": [{"supplier_id": l.supplier_id, "name": l.supplier.supplier_name,
                           "confidence": l.confidence_score, "source": l.discovery_source} for l in result["links"]],
            "provider_errors": result["provider_errors"]}


def t_recommend_suppliers(db: Session, component_id: int, buyer_profile_id: int | None = None,
                          query: str | None = None, top_n: int = 5) -> Dict[str, Any]:
    buyer = db.get(BuyerProfile, buyer_profile_id) if buyer_profile_id else None
    rec = recommend_suppliers(db, component_id, buyer, ai_providers.embedding(), query=query, top_n=top_n)
    return {"priorities_used": rec["priorities_used"], "excluded": rec["excluded"],
            "recommendations": [{k: r[k] for k in ("rank", "supplier_id", "supplier_name", "final_score",
                                                   "explanation", "risk_flags", "has_quotation")}
                                for r in rec["recommendations"]]}


def t_create_rfqs(db: Session, component_id: int, supplier_ids: List[int], buyer_profile_id: int | None = None,
                  quantity: float | None = None, run_id: int | None = None) -> Dict[str, Any]:
    from app.models.component import Component
    component = db.get(Component, component_id)
    if not component:
        raise ValueError(f"Component {component_id} not found.")
    qty = quantity or component.quantity_required
    service = RFQService(MockN8nAdapter())
    created = []
    for sid in supplier_ids:
        rfq = service.create_rfq(db, component_id, sid, qty)
        doc = generate_document(db, DocumentType.RFQ_LETTER, sid, rfq_id=rfq.id, buyer_profile_id=buyer_profile_id)
        msg = draft_message(db, sid, subject=f"Request for quotation: {component.component_name} ({qty:g} {component.unit})",
                            body=doc.content, rfq_id=rfq.id, document_id=doc.id, agent_run_id=run_id)
        created.append({"rfq_id": rfq.id, "supplier_id": sid, "document_id": doc.id, "message_id": msg.id})
    return {"rfqs": created, "note": "RFQ letters are drafted; messages await human approval before sending."}


def t_draft_document(db: Session, doc_type: str, supplier_id: int, component_id: int | None = None,
                     purchase_order_id: int | None = None, buyer_profile_id: int | None = None,
                     terms: Dict[str, Any] | None = None) -> Dict[str, Any]:
    doc = generate_document(db, DocumentType(doc_type), supplier_id, component_id=component_id,
                            purchase_order_id=purchase_order_id, buyer_profile_id=buyer_profile_id, terms=terms)
    out = {"document_id": doc.id, "doc_type": doc.doc_type.value, "title": doc.title, "version": doc.version,
           "status": doc.status.value}
    if purchase_order_id:
        # The human-readable facts a supplier email needs; the model must not quote internal ids
        from app.models.purchase_order import PurchaseOrder
        po = db.get(PurchaseOrder, purchase_order_id)
        if po is not None:
            comp = po.component
            out["order"] = {
                "po_number": po.po_number,
                "item": comp.component_name if comp else None,
                "quantity": f"{po.quantity:g} {comp.unit if comp else ''}".strip(),
                "need_by": f"{po.required_inventory_date:%d %b %Y}" if po.required_inventory_date else None,
            }
    return out


def t_draft_message(db: Session, supplier_id: int, subject: str, body: str, purchase_order_id: int | None = None,
                    rfq_id: int | None = None, document_id: int | None = None, run_id: int | None = None) -> Dict[str, Any]:
    msg = draft_message(db, supplier_id, body=body, subject=subject, purchase_order_id=purchase_order_id,
                        rfq_id=rfq_id, document_id=document_id, agent_run_id=run_id)
    return {"message_id": msg.id, "status": msg.status.value}


def t_get_tracking(db: Session, purchase_order_id: int) -> Dict[str, Any]:
    sh = db.query(Shipment).filter(Shipment.purchase_order_id == purchase_order_id).first()
    if not sh:
        return {"tracking": None, "note": "No shipment registered for this purchase order yet."}
    s = tracking_summary(db, sh)
    s.pop("path", None)
    return s


def t_assess_disruption(db: Session, purchase_order_id: int) -> Dict[str, Any]:
    return assess_disruption(db, purchase_order_id)


TOOLS: Dict[str, Callable[..., Dict[str, Any]]] = {
    "discover_suppliers": t_discover_suppliers,
    "recommend_suppliers": t_recommend_suppliers,
    "create_rfqs": t_create_rfqs,
    "draft_document": t_draft_document,
    "draft_message": t_draft_message,
    "get_tracking": t_get_tracking,
    "assess_disruption": t_assess_disruption,
}
# Tools that accept the run id so drafts link back to the agent run
RUN_AWARE = {"create_rfqs", "draft_message"}

_int = {"type": "integer"}
TOOL_SCHEMAS: List[Dict[str, Any]] = [
    {"name": "discover_suppliers", "description": "Find suppliers for a material across all sourcing providers and link them.",
     "parameters": {"type": "object", "properties": {"component_id": _int, "state": {"type": "string"}},
                    "required": ["component_id"]}},
    {"name": "recommend_suppliers", "description": "Rank linked suppliers for a material using the buyer's priorities, constraints and supplier documents.",
     "parameters": {"type": "object", "properties": {"component_id": _int, "buyer_profile_id": _int,
                                                      "query": {"type": "string"}, "top_n": _int},
                    "required": ["component_id"]}},
    {"name": "create_rfqs", "description": "Create RFQs for the given suppliers, generate RFQ letters and draft (unsent) emails.",
     "parameters": {"type": "object", "properties": {"component_id": _int, "supplier_ids": {"type": "array", "items": _int},
                                                      "buyer_profile_id": _int, "quantity": {"type": "number"}},
                    "required": ["component_id", "supplier_ids"]}},
    {"name": "draft_document", "description": "Generate a draft RFQ_LETTER, NDA, SUPPLY_AGREEMENT or PURCHASE_ORDER document.",
     "parameters": {"type": "object", "properties": {
         "doc_type": {"type": "string", "enum": [d.value for d in DocumentType]}, "supplier_id": _int,
         "component_id": _int, "purchase_order_id": _int, "buyer_profile_id": _int,
         "terms": {"type": "object", "description": "Optional overrides, e.g. payment_days, warranty_months, unit_price"}},
         "required": ["doc_type", "supplier_id"]}},
    {"name": "draft_message", "description": "Draft a message to a supplier. It is saved as DRAFT and needs human approval to send.",
     "parameters": {"type": "object", "properties": {"supplier_id": _int, "subject": {"type": "string"},
                                                      "body": {"type": "string"}, "purchase_order_id": _int,
                                                      "rfq_id": _int, "document_id": _int},
                    "required": ["supplier_id", "subject", "body"]}},
    {"name": "get_tracking", "description": "Live shipment position, remaining distance and ETA for a purchase order.",
     "parameters": {"type": "object", "properties": {"purchase_order_id": _int}, "required": ["purchase_order_id"]}},
    {"name": "assess_disruption", "description": "Expected delay, stock impact and ranked recovery options for a purchase order.",
     "parameters": {"type": "object", "properties": {"purchase_order_id": _int}, "required": ["purchase_order_id"]}},
]


# The permission a member needs for the agent to use each tool on their behalf. The agent can
# never do more than the person who started it.
TOOL_PERMISSIONS: Dict[str, str] = {
    "discover_suppliers": "sourcing.run",
    "recommend_suppliers": "data.view",
    "create_rfqs": "rfq.manage",
    "draft_document": "rfq.manage",
    "draft_message": "rfq.manage",
    "get_tracking": "data.view",
    "assess_disruption": "data.view",
}


class ToolNotPermitted(PermissionError):
    pass


def call_tool(db: Session, name: str, args: Dict[str, Any], run_id: int | None = None,
              permissions: frozenset | None = None) -> Dict[str, Any]:
    if name not in TOOLS:
        raise ValueError(f"Unknown tool '{name}'.")
    if permissions is not None and TOOL_PERMISSIONS.get(name) not in permissions:
        raise ToolNotPermitted(f"Your role does not allow the agent to use '{name}'.")
    if name in RUN_AWARE:
        args = {**args, "run_id": run_id}
    return TOOLS[name](db, **args)
