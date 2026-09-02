from pydantic import BaseModel, ConfigDict, Field
from datetime import datetime
from typing import Optional, Dict, Any

from app.models.supply_chain_event import EventType


class ProductionProgressPayload(BaseModel):
    progress_percentage: float = Field(..., ge=0, le=100)


class SupplierDelayPayload(BaseModel):
    delay_days: int = Field(..., gt=0)
    reason: Optional[str] = None


class QualityFailurePayload(BaseModel):
    rejected_quantity: int = Field(..., gt=0)
    failure_reason: Optional[str] = None


class ShipmentDispatchedPayload(BaseModel):
    dispatch_time: Optional[datetime] = None


class TransitDelayPayload(BaseModel):
    delay_days: int = Field(..., gt=0)
    reason: Optional[str] = None


class WarehouseDelayPayload(BaseModel):
    delay_days: int = Field(..., gt=0)
    reason: Optional[str] = None


PAYLOAD_SCHEMAS = {
    EventType.PRODUCTION_PROGRESS_UPDATED: ProductionProgressPayload,
    EventType.SUPPLIER_DELAY: SupplierDelayPayload,
    EventType.QUALITY_FAILURE: QualityFailurePayload,
    EventType.SHIPMENT_DISPATCHED: ShipmentDispatchedPayload,
    EventType.TRANSIT_DELAY: TransitDelayPayload,
    EventType.WAREHOUSE_DELAY: WarehouseDelayPayload,
}


class SupplyChainEventCreate(BaseModel):
    event_type: EventType
    event_timestamp: Optional[datetime] = None
    payload: Dict[str, Any]


class SupplyChainEventResponse(BaseModel):
    id: int
    purchase_order_id: int
    event_type: EventType
    event_timestamp: datetime
    payload: Dict[str, Any]
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class EventProcessingResponse(BaseModel):
    event_id: int
    purchase_order_id: int
    event_type: EventType
    status: str
    updated_prediction: Dict[str, Any]


class PredictionHistoryResponse(BaseModel):
    id: int
    purchase_order_id: int
    predicted_arrival_date: datetime
    predicted_days_remaining: float
    delay_probability: float
    risk_level: str
    is_predicted_late: bool
    triggering_event_id: Optional[int] = None
    model_info: Dict[str, Any]
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
