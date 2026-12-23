from pydantic import BaseModel, ConfigDict, Field
from datetime import datetime
from typing import Optional

from app.core.money import Amount, Currency


class QuotationCreate(BaseModel):
    price: Amount = Field(..., gt=0, description="Unit price, in `currency`")
    currency: Optional[Currency] = Field(default=None, description="ISO 4217; defaults to the organization's currency")
    lead_time_days: int = Field(..., gt=0, description="Lead time must be positive")
    quality_score: float = Field(..., ge=0, le=10, description="Quality score must be between 0 and 10")
    moq: int = Field(..., gt=0, description="MOQ must be positive")
    financial_stability_score: float = Field(..., ge=0, le=10, description="Financial stability score must be between 0 and 10")
    sustainability_score: float = Field(..., ge=0, le=10, description="Sustainability score must be between 0 and 10")
    payment_terms: str = Field(..., min_length=1, description="Payment terms must not be empty")
    capacity_flexibility_score: float = Field(..., ge=0, le=10, description="Capacity flexibility score must be between 0 and 10")


class QuotationResponse(QuotationCreate):
    currency: str
    id: int
    rfq_id: int
    supplier_id: int
    received_at: datetime

    model_config = ConfigDict(from_attributes=True)
