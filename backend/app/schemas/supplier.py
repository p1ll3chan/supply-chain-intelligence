from pydantic import BaseModel, ConfigDict
from datetime import datetime
from typing import Optional, List

class SupplierBase(BaseModel):
    supplier_name: str
    website: Optional[str] = None
    contact_email: Optional[str] = None
    contact_phone: Optional[str] = None
    location: Optional[str] = None

class SupplierCreate(SupplierBase):
    pass

class SupplierResponse(SupplierBase):
    id: int
    discovered_at: datetime
    model_config = ConfigDict(from_attributes=True)

class SupplierComponentBase(BaseModel):
    confidence_score: float
    discovery_source: Optional[str] = None
    verification_status: str

class SupplierComponentResponse(SupplierComponentBase):
    supplier_id: int
    component_id: int
    supplier: SupplierResponse
    model_config = ConfigDict(from_attributes=True)
