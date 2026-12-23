from sqlalchemy import Column, Integer, String, Float, DateTime, Boolean, JSON, Text
from sqlalchemy.sql import func
from app.database.session import Base
from app.models.tenancy import TenantOwned


class BuyerProfile(TenantOwned, Base):
    """
    The buyer's perspective: what matters to them when choosing suppliers.
    Drives preference-aware ranking and the RAG query.
    """
    __tablename__ = "buyer_profiles"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    company_name = Column(String, nullable=True)
    industry = Column(String, nullable=True)
    gstin = Column(String, nullable=True)            # India
    tax_id = Column(String(40), nullable=True)       # VAT / EIN / ABN... elsewhere

    # Delivery point (factory / warehouse)
    delivery_address = Column(Text, nullable=True)
    delivery_city = Column(String, nullable=True)
    delivery_state = Column(String, nullable=True)
    delivery_country = Column(String(2), nullable=True)   # ISO 3166-1 alpha-2
    delivery_latitude = Column(Float, nullable=True)
    delivery_longitude = Column(Float, nullable=True)

    # Priorities, 0..1 each, normalised at scoring time:
    # cost, speed, quality, reliability, proximity, sustainability
    priorities = Column(JSON, nullable=False, default=dict)

    # Hard constraints
    max_distance_km = Column(Float, nullable=True)
    required_certifications = Column(JSON, nullable=True)   # list[str]
    preferred_states = Column(JSON, nullable=True)          # list[str], soft preference
    prefer_msme = Column(Boolean, nullable=False, default=False)
    verified_only = Column(Boolean, nullable=False, default=False)

    # Free text, in the buyer's own words ("we need food-grade packaging, no Chinese imports...")
    requirements_notes = Column(Text, nullable=True)

    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
