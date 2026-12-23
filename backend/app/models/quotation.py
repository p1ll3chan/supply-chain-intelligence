from sqlalchemy import Column, Integer, Float, ForeignKey, DateTime, String
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.core.money import MoneyColumn
from app.database.session import Base
from app.models.tenancy import TenantOwned


class SupplierQuotation(TenantOwned, Base):
    __tablename__ = "supplier_quotations"

    id = Column(Integer, primary_key=True, index=True)
    rfq_id = Column(Integer, ForeignKey("rfqs.id"), nullable=False)
    supplier_id = Column(Integer, ForeignKey("suppliers.id"), nullable=False)
    price = Column(MoneyColumn, nullable=False)                # unit price, exact
    currency = Column(String(3), nullable=False)               # ISO 4217, as quoted
    lead_time_days = Column(Integer, nullable=False)
    quality_score = Column(Float, nullable=False)
    moq = Column(Integer, nullable=False)
    financial_stability_score = Column(Float, nullable=False)
    sustainability_score = Column(Float, nullable=False)
    payment_terms = Column(String, nullable=False)
    capacity_flexibility_score = Column(Float, nullable=False)
    received_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    rfq = relationship("RFQ", back_populates="quotations")
    supplier = relationship("Supplier", back_populates="quotations")
    purchase_orders = relationship("PurchaseOrder", back_populates="quotation")
