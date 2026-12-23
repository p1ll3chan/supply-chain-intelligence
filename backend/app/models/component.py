from sqlalchemy import Column, Integer, String, Float, Date, DateTime, Text, JSON
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.database.session import Base
from app.models.tenancy import TenantOwned

class Component(TenantOwned, Base):
    __tablename__ = "components"

    id = Column(Integer, primary_key=True, index=True)
    component_name = Column(String, index=True, nullable=False)
    component_category = Column(String, index=True, nullable=False)
    quantity_required = Column(Float, nullable=False)
    unit = Column(String, nullable=False)
    required_date = Column(Date, nullable=False)
    # Industry-agnostic material attributes
    industry = Column(String, index=True, nullable=True)       # e.g. Textiles, Automotive, FMCG, Construction
    hsn_code = Column(String, index=True, nullable=True)       # Indian HSN classification (GST)
    description = Column(Text, nullable=True)
    specifications = Column(JSON, nullable=True)               # grade, dimensions, standards (BIS/ISO), etc.
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    suppliers = relationship("SupplierComponent", back_populates="component")
    rfqs = relationship("RFQ", back_populates="component")
    scores = relationship("SupplierScore", back_populates="component")
    purchase_orders = relationship("PurchaseOrder", back_populates="component")
    inventory_profile = relationship("InventoryProfile", back_populates="component", uselist=False)
