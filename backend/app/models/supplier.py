from sqlalchemy import Column, Integer, String, Float, ForeignKey, DateTime
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.database.session import Base

class Supplier(Base):
    __tablename__ = "suppliers"

    id = Column(Integer, primary_key=True, index=True)
    supplier_name = Column(String, index=True, nullable=False, unique=True)
    website = Column(String, nullable=True)
    contact_email = Column(String, nullable=True)
    contact_phone = Column(String, nullable=True)
    location = Column(String, nullable=True)
    discovered_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    components = relationship("SupplierComponent", back_populates="supplier")
    rfqs = relationship("RFQ", back_populates="supplier")
    quotations = relationship("SupplierQuotation", back_populates="supplier")
    scores = relationship("SupplierScore", back_populates="supplier")
    documents = relationship("Document", back_populates="supplier")
    purchase_orders = relationship("PurchaseOrder", back_populates="supplier")

class SupplierComponent(Base):
    __tablename__ = "supplier_components"

    supplier_id = Column(Integer, ForeignKey("suppliers.id"), primary_key=True)
    component_id = Column(Integer, ForeignKey("components.id"), primary_key=True)
    confidence_score = Column(Float, nullable=False, default=0.0)
    discovery_source = Column(String, nullable=True)
    verification_status = Column(String, nullable=False, default="pending") # pending, verified, rejected

    # Relationships
    supplier = relationship("Supplier", back_populates="components")
    component = relationship("Component", back_populates="suppliers")
