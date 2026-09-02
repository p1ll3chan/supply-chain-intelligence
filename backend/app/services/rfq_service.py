from sqlalchemy.orm import Session
from datetime import datetime, timezone
from typing import Dict, Any

from app.models.rfq import RFQ, RFQStatus
from app.models.component import Component
from app.models.supplier import Supplier
from app.services.automation.adapter import AutomationAdapter

class RFQService:
    def __init__(self, adapter: AutomationAdapter):
        self.adapter = adapter

    def generate_rfq_payload(self, rfq: RFQ, component: Component, supplier: Supplier) -> Dict[str, Any]:
        """
        Generates a structured RFQ payload to be sent to the supplier.
        Requests specific evaluation metrics required for supply chain intelligence.
        """
        return {
            "rfq_id": rfq.id,
            "component": {
                "id": component.id,
                "name": component.component_name,
                "category": component.component_category,
                "quantity_requested": rfq.quantity_requested,
                "unit": component.unit,
                "required_date": component.required_date.isoformat()
            },
            "supplier": {
                "id": supplier.id,
                "name": supplier.supplier_name,
                "email": supplier.contact_email
            },
            "requested_information": [
                "Price",
                "Lead Time",
                "Quality Score",
                "MOQ",
                "Financial Stability",
                "Sustainability Score",
                "Payment Terms",
                "Capacity Flexibility"
            ],
            "message": f"Please provide a quotation for {rfq.quantity_requested} {component.unit} of {component.component_name}."
        }

    def create_rfq(self, db: Session, component_id: int, supplier_id: int, quantity: float) -> RFQ:
        component = db.query(Component).filter(Component.id == component_id).first()
        if not component:
            raise ValueError(f"Component with ID {component_id} not found.")

        supplier = db.query(Supplier).filter(Supplier.id == supplier_id).first()
        if not supplier:
            raise ValueError(f"Supplier with ID {supplier_id} not found.")

        rfq = RFQ(
            component_id=component_id,
            supplier_id=supplier_id,
            quantity_requested=quantity,
            status=RFQStatus.DRAFT
        )
        db.add(rfq)
        db.commit()
        db.refresh(rfq)
        return rfq

    def send_rfq(self, db: Session, rfq_id: int) -> RFQ:
        rfq = db.query(RFQ).filter(RFQ.id == rfq_id).first()
        if not rfq:
            raise ValueError(f"RFQ {rfq_id} not found.")

        component = db.query(Component).filter(Component.id == rfq.component_id).first()
        supplier = db.query(Supplier).filter(Supplier.id == rfq.supplier_id).first()

        rfq.status = RFQStatus.READY
        db.commit()

        payload = self.generate_rfq_payload(rfq, component, supplier)
        
        success = self.adapter.send_rfq(payload)

        if success:
            rfq.status = RFQStatus.SENT
            rfq.sent_at = datetime.now(timezone.utc)
        else:
            rfq.status = RFQStatus.FAILED

        db.commit()
        db.refresh(rfq)
        return rfq
