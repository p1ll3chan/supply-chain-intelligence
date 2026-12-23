from pydantic import BaseModel, ConfigDict, Field
from datetime import datetime
from datetime import date
from typing import Optional

from app.core.money import Amount
from app.models.purchase_order import POStatus


class PurchaseOrderCreate(BaseModel):
    component_id: int
    supplier_id: int
    quotation_id: int
    quantity: float = Field(..., gt=0, description="Quantity must be positive")
    unit_price: Amount = Field(..., gt=0, description="Unit price, in the quotation's currency")
    required_inventory_date: datetime
    promised_delivery_date: Optional[datetime] = None


class PurchaseOrderResponse(BaseModel):
    id: int
    po_number: str
    component_id: int
    supplier_id: int
    quotation_id: int
    quantity: float
    unit_price: Amount
    total_value: Amount
    order_date: datetime
    required_inventory_date: datetime
    promised_delivery_date: Optional[datetime] = None
    status: POStatus
    created_at: datetime
    updated_at: Optional[datetime] = None
    # Prices are in the currency the supplier quoted; the PO keeps it for good
    currency: str
    # Snapshot in the organization's currency, taken when the PO was created (empty: no rate)
    org_currency: Optional[str] = None
    fx_rate: Optional[Amount] = None
    fx_rate_date: Optional[date] = None
    total_value_org: Optional[Amount] = None
    supplier_name: Optional[str] = None

    model_config = ConfigDict(from_attributes=True)


class StatusUpdate(BaseModel):
    status: POStatus
