from pydantic import BaseModel, ConfigDict, Field, field_validator
from datetime import date, datetime
from typing import Optional, Dict, Any

class ComponentBase(BaseModel):
    component_name: str = Field(..., min_length=1, description="Name of the component must not be empty.")
    component_category: str
    quantity_required: float = Field(..., gt=0, description="Quantity required must be strictly positive.")
    unit: str
    required_date: date
    industry: Optional[str] = None
    hsn_code: Optional[str] = None
    description: Optional[str] = None
    specifications: Optional[Dict[str, Any]] = None

    @field_validator('component_name')
    @classmethod
    def name_must_not_be_whitespace_only(cls, v: str) -> str:
        if not v.strip():
            raise ValueError('Component name must not be empty or whitespace only.')
        return v

class ComponentCreate(ComponentBase):
    pass

class ComponentResponse(ComponentBase):
    id: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)
