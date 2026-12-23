from sqlalchemy import Column, Integer, Float, ForeignKey, DateTime, String, UniqueConstraint, Enum as SQLEnum
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
import enum
from app.database.session import Base
from app.models.tenancy import TenantOwned


class POStatus(str, enum.Enum):
    DRAFT = "DRAFT"
    APPROVED = "APPROVED"
    PLACED = "PLACED"
    IN_PROGRESS = "IN_PROGRESS"
    DELIVERED = "DELIVERED"
    CANCELLED = "CANCELLED"


class PurchaseOrder(TenantOwned, Base):
    __tablename__ = "purchase_orders"
    __table_args__ = (UniqueConstraint("organization_id", "po_number", name="uq_purchase_orders_org_number"),)

    id = Column(Integer, primary_key=True, index=True)
    po_number = Column(String, nullable=False, index=True)       # unique per organization
    component_id = Column(Integer, ForeignKey("components.id"), nullable=False)
    supplier_id = Column(Integer, ForeignKey("suppliers.id"), nullable=False)
    quotation_id = Column(Integer, ForeignKey("supplier_quotations.id"), nullable=False)
    quantity = Column(Float, nullable=False)
    unit_price = Column(Float, nullable=False)
    total_value = Column(Float, nullable=False)
    order_date = Column(DateTime(timezone=True), server_default=func.now())
    required_inventory_date = Column(DateTime(timezone=True), nullable=False)
    promised_delivery_date = Column(DateTime(timezone=True), nullable=True)
    status = Column(SQLEnum(POStatus), default=POStatus.DRAFT, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    # Relationships
    component = relationship("Component", back_populates="purchase_orders")
    supplier = relationship("Supplier", back_populates="purchase_orders")
    quotation = relationship("SupplierQuotation", back_populates="purchase_orders")

    @property
    def currency(self) -> str:
        """Prices on a PO are in the currency the supplier quoted."""
        return (self.quotation.currency if self.quotation is not None else None) or "USD"

    @property
    def supplier_name(self):
        """Shown next to the PO; loaded through the tenant-scoped relationship."""
        return self.supplier.supplier_name if self.supplier is not None else None
    events = relationship("SupplyChainEvent", back_populates="purchase_order")
    prediction_history = relationship("PredictionHistory", back_populates="purchase_order")
