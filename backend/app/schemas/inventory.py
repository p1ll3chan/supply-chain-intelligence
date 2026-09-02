from pydantic import BaseModel, ConfigDict, Field
from datetime import datetime
from typing import Optional


class InventoryProfileCreate(BaseModel):
    component_id: int
    current_stock: float = Field(..., ge=0)
    reserved_stock: float = Field(..., ge=0)
    safety_stock: float = Field(..., ge=0)
    daily_consumption: float = Field(..., gt=0)


class InventoryProfileResponse(BaseModel):
    id: int
    component_id: int
    current_stock: float
    reserved_stock: float
    safety_stock: float
    daily_consumption: float
    created_at: datetime
    updated_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)


class InventoryRiskResponse(BaseModel):
    purchase_order_id: int
    po_number: str
    component_id: int
    component_name: str
    projected_stock_at_arrival: float
    available_stock: float
    days_until_stockout: float
    days_until_arrival: float
    stockout_risk: bool
    safety_stock_violation: bool
    production_units_at_risk: int
    is_critical: bool
    risk_summary: str
    inventory_profile: dict
