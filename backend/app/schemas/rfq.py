from pydantic import BaseModel, ConfigDict
from datetime import datetime
from typing import Optional
from app.models.rfq import RFQStatus

class RFQBase(BaseModel):
    component_id: int
    supplier_id: int
    quantity_requested: float

class RFQCreate(RFQBase):
    pass

class RFQResponse(RFQBase):
    id: int
    status: RFQStatus
    created_at: datetime
    sent_at: Optional[datetime] = None

    model_config = ConfigDict(from_attributes=True)
