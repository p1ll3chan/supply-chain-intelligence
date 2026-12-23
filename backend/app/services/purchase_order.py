from sqlalchemy.orm import Session
from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional, Union

from app.core.money import format_money, line_total, to_decimal
from app.services import fx

from app.models.purchase_order import PurchaseOrder, POStatus
from app.models.component import Component
from app.models.supplier import Supplier, SupplierComponent
from app.models.quotation import SupplierQuotation


def generate_po_number(db: Session) -> str:
    """Generate a unique PO number."""
    last_po = db.query(PurchaseOrder).order_by(PurchaseOrder.id.desc()).first()
    if last_po:
        last_num = int(last_po.po_number.split("-")[-1])
        return f"PO-{last_num + 1:06d}"
    return "PO-000001"


def create_purchase_order(
    db: Session,
    component_id: int,
    supplier_id: int,
    quotation_id: int,
    quantity: float,
    unit_price: Union[Decimal, float, str],
    required_inventory_date: datetime,
    promised_delivery_date: Optional[datetime] = None,
) -> PurchaseOrder:
    """
    Create a new purchase order.
    Validates supplier-component relationship and quotation linkage.
    """
    # Validate component exists
    component = db.query(Component).filter(Component.id == component_id).first()
    if not component:
        raise ValueError(f"Component with ID {component_id} not found.")

    # Validate supplier exists
    supplier = db.query(Supplier).filter(Supplier.id == supplier_id).first()
    if not supplier:
        raise ValueError(f"Supplier with ID {supplier_id} not found.")

    # Validate supplier-component relationship
    link = (
        db.query(SupplierComponent)
        .filter(
            SupplierComponent.supplier_id == supplier_id,
            SupplierComponent.component_id == component_id,
        )
        .first()
    )
    if not link:
        raise ValueError(
            f"Supplier {supplier_id} is not linked to component {component_id}."
        )

    # Validate quotation exists and is linked correctly
    quotation = db.query(SupplierQuotation).filter(SupplierQuotation.id == quotation_id).first()
    if not quotation:
        raise ValueError(f"Quotation with ID {quotation_id} not found.")

    if quotation.supplier_id != supplier_id:
        raise ValueError(
            f"Quotation {quotation_id} does not belong to supplier {supplier_id}."
        )

    # Exact total in the quotation's currency; the PO keeps that currency for good
    currency = quotation.currency
    unit_price = to_decimal(unit_price)
    total_value = line_total(quantity, unit_price, currency)
    conversion = fx.snapshot(db, total_value, currency, datetime.now(timezone.utc).date())

    # Generate PO number
    po_number = generate_po_number(db)

    po = PurchaseOrder(
        po_number=po_number,
        component_id=component_id,
        supplier_id=supplier_id,
        quotation_id=quotation_id,
        quantity=quantity,
        currency=currency,
        unit_price=unit_price,
        total_value=total_value,
        **conversion,
        required_inventory_date=required_inventory_date,
        promised_delivery_date=promised_delivery_date,
        status=POStatus.DRAFT,
    )
    db.add(po)
    from app.auth.permissions import Perm
    from app.services.notifications.inbox import notify
    notify(db, "po.needs_approval", f"{po_number} needs approval",
           permissions=[Perm.PO_APPROVE], link="#orders", email=True,
           body=f"{supplier.supplier_name}: {quantity:g} × {component.component_name}, total {format_money(total_value, currency)}.")
    db.commit()
    db.refresh(po)
    return po


def update_purchase_order_status(
    db: Session,
    po_id: int,
    new_status: POStatus,
) -> PurchaseOrder:
    """
    Update the status of a purchase order.
    Validates status transitions.
    """
    po = db.query(PurchaseOrder).filter(PurchaseOrder.id == po_id).first()
    if not po:
        raise ValueError(f"Purchase order {po_id} not found.")

    # Define valid transitions
    valid_transitions = {
        POStatus.DRAFT: [POStatus.APPROVED, POStatus.CANCELLED],
        POStatus.APPROVED: [POStatus.PLACED, POStatus.CANCELLED],
        POStatus.PLACED: [POStatus.IN_PROGRESS, POStatus.CANCELLED],
        POStatus.IN_PROGRESS: [POStatus.DELIVERED, POStatus.CANCELLED],
        POStatus.DELIVERED: [],
        POStatus.CANCELLED: [],
    }

    allowed = valid_transitions.get(po.status, [])
    if new_status not in allowed:
        raise ValueError(
            f"Cannot transition from {po.status.value} to {new_status.value}. "
            f"Allowed transitions: {[s.value for s in allowed]}"
        )

    po.status = new_status
    db.commit()
    db.refresh(po)
    return po


def get_purchase_order(db: Session, po_id: int) -> PurchaseOrder:
    """Get a purchase order by ID."""
    po = db.query(PurchaseOrder).filter(PurchaseOrder.id == po_id).first()
    if not po:
        raise ValueError(f"Purchase order {po_id} not found.")
    return po


def list_purchase_orders(
    db: Session,
    skip: int = 0,
    limit: int = 100,
) -> list[PurchaseOrder]:
    """List all purchase orders."""
    return db.query(PurchaseOrder).offset(skip).limit(limit).all()


def delete_purchase_order(db: Session, po_id: int) -> None:
    """Delete a purchase order. Only DRAFT or CANCELLED orders can be deleted."""
    po = db.query(PurchaseOrder).filter(PurchaseOrder.id == po_id).first()
    if not po:
        raise ValueError(f"Purchase order {po_id} not found.")
    if po.status not in (POStatus.DRAFT, POStatus.CANCELLED):
        raise ValueError(
            f"Cannot delete PO in {po.status.value} status. "
            "Only DRAFT or CANCELLED orders can be deleted."
        )
    db.delete(po)
    db.commit()
