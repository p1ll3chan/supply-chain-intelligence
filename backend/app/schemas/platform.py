"""Schemas for sourcing, buyer profiles, paperwork, messaging, agent runs and tracking."""
from datetime import datetime
from typing import Any, Dict, List, Optional

from app.core.money import Amount
from pydantic import BaseModel, ConfigDict, Field

from app.models.procurement_document import DocumentStatus, DocumentType, MessageChannel
from app.models.shipment import TransportMode


# ---- sourcing --------------------------------------------------------------
class ListingResponse(BaseModel):
    id: int
    product_name: str
    category: Optional[str] = None
    hsn_code: Optional[str] = None
    price: Optional[Amount] = None
    price_unit: Optional[str] = None
    currency: str
    moq: Optional[float] = None
    moq_unit: Optional[str] = None
    source: Optional[str] = None
    source_url: Optional[str] = None
    model_config = ConfigDict(from_attributes=True)


class SupplierProfileResponse(BaseModel):
    id: int
    supplier_name: str
    website: Optional[str] = None
    contact_email: Optional[str] = None
    contact_phone: Optional[str] = None
    location: Optional[str] = None
    gstin: Optional[str] = None
    udyam_number: Optional[str] = None
    enterprise_type: Optional[str] = None
    business_type: Optional[str] = None
    city: Optional[str] = None
    district: Optional[str] = None
    state: Optional[str] = None
    pincode: Optional[str] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    industries: Optional[List[str]] = None
    certifications: Optional[List[str]] = None
    source: Optional[str] = None
    is_verified: bool
    listings: List[ListingResponse] = []
    model_config = ConfigDict(from_attributes=True)


class ImportResult(BaseModel):
    source: str
    rows_read: int
    suppliers_created: int
    suppliers_merged: int
    listings_upserted: int
    errors: List[Dict[str, Any]]


# ---- buyer profile ---------------------------------------------------------
class Priorities(BaseModel):
    cost: float = Field(0.25, ge=0, le=1)
    speed: float = Field(0.2, ge=0, le=1)
    quality: float = Field(0.2, ge=0, le=1)
    reliability: float = Field(0.2, ge=0, le=1)
    proximity: float = Field(0.1, ge=0, le=1)
    sustainability: float = Field(0.05, ge=0, le=1)


class BuyerProfileBase(BaseModel):
    name: str = Field(..., min_length=1)
    company_name: Optional[str] = None
    industry: Optional[str] = None
    gstin: Optional[str] = None
    delivery_address: Optional[str] = None
    delivery_city: Optional[str] = None
    delivery_state: Optional[str] = None
    delivery_latitude: Optional[float] = Field(None, ge=-90, le=90)
    delivery_longitude: Optional[float] = Field(None, ge=-180, le=180)
    priorities: Priorities = Priorities()
    max_distance_km: Optional[float] = Field(None, gt=0)
    required_certifications: Optional[List[str]] = None
    preferred_states: Optional[List[str]] = None
    prefer_msme: bool = False
    verified_only: bool = False
    requirements_notes: Optional[str] = None


class BuyerProfileCreate(BuyerProfileBase):
    pass


class BuyerProfileUpdate(BaseModel):
    name: Optional[str] = None
    company_name: Optional[str] = None
    industry: Optional[str] = None
    gstin: Optional[str] = None
    delivery_address: Optional[str] = None
    delivery_city: Optional[str] = None
    delivery_state: Optional[str] = None
    delivery_latitude: Optional[float] = Field(None, ge=-90, le=90)
    delivery_longitude: Optional[float] = Field(None, ge=-180, le=180)
    priorities: Optional[Priorities] = None
    max_distance_km: Optional[float] = Field(None, gt=0)
    required_certifications: Optional[List[str]] = None
    preferred_states: Optional[List[str]] = None
    prefer_msme: Optional[bool] = None
    verified_only: Optional[bool] = None
    requirements_notes: Optional[str] = None


class BuyerProfileResponse(BuyerProfileBase):
    id: int
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


# ---- paperwork & messaging -------------------------------------------------
class DocumentGenerate(BaseModel):
    doc_type: DocumentType
    supplier_id: int
    component_id: Optional[int] = None
    purchase_order_id: Optional[int] = None
    rfq_id: Optional[int] = None
    buyer_profile_id: Optional[int] = None
    terms: Optional[Dict[str, Any]] = None


class ProcurementDocumentResponse(BaseModel):
    id: int
    doc_type: DocumentType
    status: DocumentStatus
    title: str
    content: str
    version: int
    supplier_id: int
    component_id: Optional[int] = None
    rfq_id: Optional[int] = None
    purchase_order_id: Optional[int] = None
    buyer_profile_id: Optional[int] = None
    terms: Optional[Dict[str, Any]] = None
    created_by: str
    created_at: datetime
    model_config = ConfigDict(from_attributes=True)


class DocumentStatusUpdate(BaseModel):
    status: DocumentStatus


class MessageResponse(BaseModel):
    id: int
    supplier_id: int
    direction: str
    channel: str
    status: str
    subject: Optional[str] = None
    body: str
    rfq_id: Optional[int] = None
    purchase_order_id: Optional[int] = None
    document_id: Optional[int] = None
    agent_run_id: Optional[int] = None
    created_at: datetime
    sent_at: Optional[datetime] = None
    model_config = ConfigDict(from_attributes=True)


class MessageApprove(BaseModel):
    subject: Optional[str] = None
    body: Optional[str] = None


class InboundMessage(BaseModel):
    supplier_id: int
    body: str = Field(..., min_length=1)
    subject: Optional[str] = None
    channel: MessageChannel = MessageChannel.EMAIL
    rfq_id: Optional[int] = None
    purchase_order_id: Optional[int] = None


# ---- agent -----------------------------------------------------------------
class AgentContext(BaseModel):
    component_id: Optional[int] = None
    supplier_id: Optional[int] = None
    purchase_order_id: Optional[int] = None
    buyer_profile_id: Optional[int] = None
    state: Optional[str] = None
    quantity: Optional[float] = Field(None, gt=0)
    top_n: Optional[int] = Field(None, ge=1, le=20)
    rfq_count: Optional[int] = Field(None, ge=1, le=10)
    terms: Optional[Dict[str, Any]] = None


class AgentRunRequest(BaseModel):
    goal: str = Field(..., min_length=3, max_length=2000)
    context: AgentContext = AgentContext()


class AgentRunResponse(BaseModel):
    id: int
    goal: str
    mode: str
    status: str
    context: Optional[Dict[str, Any]] = None
    steps: List[Dict[str, Any]]
    summary: Optional[str] = None
    created_at: datetime
    finished_at: Optional[datetime] = None
    model_config = ConfigDict(from_attributes=True)


# ---- tracking --------------------------------------------------------------
class ShipmentCreate(BaseModel):
    carrier: Optional[str] = None
    tracking_number: Optional[str] = None
    vehicle_number: Optional[str] = None
    mode: TransportMode = TransportMode.ROAD
    origin_name: Optional[str] = None
    origin_latitude: Optional[float] = Field(None, ge=-90, le=90)
    origin_longitude: Optional[float] = Field(None, ge=-180, le=180)
    destination_name: Optional[str] = None
    destination_latitude: Optional[float] = Field(None, ge=-90, le=90)
    destination_longitude: Optional[float] = Field(None, ge=-180, le=180)
    buyer_profile_id: Optional[int] = Field(None, description="Use this buyer's delivery point as destination")


class LocationPingIn(BaseModel):
    latitude: float = Field(..., ge=-90, le=90)
    longitude: float = Field(..., ge=-180, le=180)
    speed_kmph: Optional[float] = Field(None, ge=0)
    recorded_at: Optional[datetime] = None
    source: Optional[str] = None
