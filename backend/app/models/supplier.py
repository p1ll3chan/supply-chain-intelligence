from sqlalchemy import Column, Integer, String, Float, ForeignKey, DateTime, Boolean, JSON, Text, UniqueConstraint
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.core.money import MoneyColumn
from app.database.session import Base
from app.models.tenancy import TenantOwned


class Supplier(TenantOwned, Base):
    __tablename__ = "suppliers"
    __table_args__ = (UniqueConstraint("organization_id", "supplier_name", name="uq_suppliers_org_name"),)

    id = Column(Integer, primary_key=True, index=True)
    supplier_name = Column(String, index=True, nullable=False)   # unique per organization
    website = Column(String, nullable=True)
    contact_email = Column(String, nullable=True)
    contact_phone = Column(String, nullable=True)
    location = Column(String, nullable=True)
    discovered_at = Column(DateTime(timezone=True), server_default=func.now())

    # Business identity. tax_id is the country's business tax number (VAT, EIN, ABN...);
    # gstin/udyam_number are the Indian registrations used by the India regional module.
    country = Column(String(2), index=True, nullable=True)   # ISO 3166-1 alpha-2
    tax_id = Column(String(40), nullable=True)
    gstin = Column(String, index=True, nullable=True)
    udyam_number = Column(String, index=True, nullable=True)
    enterprise_type = Column(String, nullable=True)   # micro, small, medium, large
    business_type = Column(String, nullable=True)     # manufacturer, distributor, trader, exporter
    year_established = Column(Integer, nullable=True)

    # Address / geo
    address = Column(Text, nullable=True)
    city = Column(String, index=True, nullable=True)
    district = Column(String, nullable=True)
    state = Column(String, index=True, nullable=True)
    pincode = Column(String, nullable=True)           # postal code (PIN code in India)
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)

    # Capabilities
    industries = Column(JSON, nullable=True)          # list[str]
    certifications = Column(JSON, nullable=True)      # list[str], e.g. ["ISO 9001", "BIS"]

    # Provenance
    source = Column(String, nullable=True)            # indiamart, tradeindia, gem, udyam, manual, mock
    source_ref = Column(String, nullable=True)        # id / URL in the source system
    is_verified = Column(Boolean, nullable=False, default=False)

    # Relationships
    components = relationship("SupplierComponent", back_populates="supplier")
    rfqs = relationship("RFQ", back_populates="supplier")
    quotations = relationship("SupplierQuotation", back_populates="supplier")
    scores = relationship("SupplierScore", back_populates="supplier")
    documents = relationship("Document", back_populates="supplier")
    purchase_orders = relationship("PurchaseOrder", back_populates="supplier")
    listings = relationship("SupplierListing", back_populates="supplier", cascade="all, delete-orphan")


class SupplierComponent(TenantOwned, Base):
    __tablename__ = "supplier_components"

    supplier_id = Column(Integer, ForeignKey("suppliers.id"), primary_key=True)
    component_id = Column(Integer, ForeignKey("components.id"), primary_key=True)
    confidence_score = Column(Float, nullable=False, default=0.0)
    discovery_source = Column(String, nullable=True)
    verification_status = Column(String, nullable=False, default="pending") # pending, verified, rejected

    # Relationships
    supplier = relationship("Supplier", back_populates="components")
    component = relationship("Component", back_populates="suppliers")


class SupplierListing(TenantOwned, Base):
    """A product a supplier advertises on a marketplace or catalogue (not live stock)."""
    __tablename__ = "supplier_listings"

    id = Column(Integer, primary_key=True, index=True)
    supplier_id = Column(Integer, ForeignKey("suppliers.id"), nullable=False, index=True)
    product_name = Column(String, index=True, nullable=False)
    category = Column(String, index=True, nullable=True)
    hsn_code = Column(String, nullable=True)
    price = Column(MoneyColumn, nullable=True)
    price_unit = Column(String, nullable=True)        # per kg, per piece, per metre...
    currency = Column(String(3), nullable=False, default="INR")   # ISO 4217
    moq = Column(Float, nullable=True)
    moq_unit = Column(String, nullable=True)
    source = Column(String, nullable=True)
    source_url = Column(String, nullable=True)
    listed_at = Column(DateTime(timezone=True), server_default=func.now())

    supplier = relationship("Supplier", back_populates="listings")
