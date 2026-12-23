from pydantic import BaseModel, ConfigDict, Field
from datetime import datetime
from typing import Optional
from app.models.purchase_order import POStatus


class PurchaseOrderCreate(BaseModel):
    component_id: int
    supplier_id: int
    quotation_id: int
    quantity: float = Field(..., gt=0, description="Quantity must be positive")
    unit_price: float = Field(..., gt=0, description="Unit price must be positive")
    required_inventory_date: datetime
    promised_delivery_date: Optional[datetime] = None


class PurchaseOrderResponse(BaseModel):
    id: int
    po_number: str
    component_id: int
    supplier_id: int
    quotation_id: int
    quantity: float
    unit_price: float
    total_value: float
    order_date: datetime
    required_inventory_date: datetime
    promised_delivery_date: Optional[datetime] = None
    status: POStatus
    created_at: datetime
    updated_at: Optional[datetime] = None
    # The currency of the supplier's quotation; prices on the PO are in it
    currency: str = "USD"
    supplier_name: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class StatusUpdate(BaseModel):
    status: POStatus
