"""Everything the Deliveries page needs in one read: shipments on the map, and POs ready to ship."""
from typing import Any, Dict

from sqlalchemy.orm import Session

from app.models.purchase_order import POStatus, PurchaseOrder
from app.models.shipment import Shipment, ShipmentStatus
from app.services.tracking import tracking_summary


def _po_brief(po: PurchaseOrder) -> Dict[str, Any]:
    comp, sup = po.component, po.supplier
    return {
        "purchase_order_id": po.id,
        "po_number": po.po_number,
        "po_status": po.status.value,
        "component_name": comp.component_name if comp else None,
        "quantity": po.quantity,
        "unit": comp.unit if comp else None,
        "supplier_id": po.supplier_id,
        "supplier_name": sup.supplier_name if sup else None,
        "supplier_location": (sup.location if sup else None),
        "supplier_latitude": sup.latitude if sup else None,
        "supplier_longitude": sup.longitude if sup else None,
        "required_by": po.required_inventory_date.isoformat() if po.required_inventory_date else None,
    }


def list_deliveries(db: Session) -> Dict[str, Any]:
    deliveries = []
    for shipment in db.query(Shipment).all():
        po = db.query(PurchaseOrder).filter(PurchaseOrder.id == shipment.purchase_order_id).first()
        if po is None:
            continue
        deliveries.append({
            **_po_brief(po),
            "shipment_id": shipment.id,
            "provider": shipment.external_provider,
            "fleetbase_order_id": shipment.external_order_id,
            "fleetbase_status": shipment.external_status,
            "tracking_number": shipment.tracking_number,
            "driver": ({"id": shipment.external_driver_id, "name": shipment.external_driver_name}
                       if shipment.external_driver_id else None),
            "synced_at": shipment.external_synced_at.isoformat() if shipment.external_synced_at else None,
            "tracking": tracking_summary(db, shipment),
        })
    # Active first (stalled, then moving, then waiting), then by need-by date
    rank = {ShipmentStatus.STALLED.value: 0, ShipmentStatus.IN_TRANSIT.value: 1,
            ShipmentStatus.PENDING.value: 2, ShipmentStatus.ARRIVED.value: 3}
    deliveries.sort(key=lambda d: (rank.get(d["tracking"]["status"], 9), d["required_by"] or ""))

    shipped = {s.purchase_order_id for s in db.query(Shipment.purchase_order_id).all()}
    ready = [
        _po_brief(po)
        for po in db.query(PurchaseOrder)
        .filter(PurchaseOrder.status.in_([POStatus.PLACED, POStatus.IN_PROGRESS]))
        .order_by(PurchaseOrder.required_inventory_date.asc())
        .all()
        if po.id not in shipped
    ]
    return {"deliveries": deliveries, "ready_to_ship": ready}
