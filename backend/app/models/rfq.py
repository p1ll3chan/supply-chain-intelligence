from sqlalchemy import Column, Integer, Float, ForeignKey, DateTime, String, Enum as SQLEnum
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
import enum
from app.database.session import Base
from app.models.tenancy import TenantOwned

class RFQStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    READY = "READY"
    SENT = "SENT"
    FAILED = "FAILED"

class RFQ(TenantOwned, Base):
    __tablename__ = "rfqs"

    id = Column(Integer, primary_key=True, index=True)
    component_id = Column(Integer, ForeignKey("components.id"), nullable=False)
    supplier_id = Column(Integer, ForeignKey("suppliers.id"), nullable=False)
    quantity_requested = Column(Float, nullable=False)
    status = Column(SQLEnum(RFQStatus), default=RFQStatus.DRAFT, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    sent_at = Column(DateTime(timezone=True), nullable=True)

    # Relationships
    component = relationship("Component", back_populates="rfqs")
    supplier = relationship("Supplier", back_populates="rfqs")
    quotations = relationship("SupplierQuotation", back_populates="rfq")
