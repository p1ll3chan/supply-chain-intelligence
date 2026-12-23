from sqlalchemy import Column, Date, Integer, Float, ForeignKey, DateTime, String, UniqueConstraint, Enum as SQLEnum
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
import enum
from app.core.money import MoneyColumn, RateColumn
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
    # Money is exact and keeps the currency it was quoted in for the PO's whole life
    currency = Column(String(3), nullable=False)                 # ISO 4217
    unit_price = Column(MoneyColumn, nullable=False)
    total_value = Column(MoneyColumn, nullable=False)            # rounded to the currency's minor unit
    # Snapshot into the organization's reporting currency, taken when the PO is created.
    # Empty when no rate was on file; later rate updates never change it.
    org_currency = Column(String(3), nullable=True)
    fx_rate = Column(RateColumn, nullable=True)                  # 1 unit of `currency` in org_currency
    fx_rate_date = Column(Date, nullable=True)
    total_value_org = Column(MoneyColumn, nullable=True)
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
    def supplier_name(self):
        """Shown next to the PO; loaded through the tenant-scoped relationship."""
        return self.supplier.supplier_name if self.supplier is not None else None
    events = relationship("SupplyChainEvent", back_populates="purchase_order")
    prediction_history = relationship("PredictionHistory", back_populates="purchase_order")


from sqlalchemy import event, text  # noqa: E402


@event.listens_for(PurchaseOrder, "before_insert")
def _default_currency(mapper, connection, po: PurchaseOrder) -> None:
    """A PO always records a currency: its quotation's, else the organization's default.
    (create_purchase_order sets it explicitly; this covers imports, scripts and fixtures.)"""
    if po.currency:
        return
    cur = None
    if po.quotation_id is not None:
        cur = connection.execute(text("SELECT currency FROM supplier_quotations WHERE id = :i"),
                                 {"i": po.quotation_id}).scalar()
    if not cur and po.organization_id is not None:
        cur = connection.execute(text("SELECT default_currency FROM organizations WHERE id = :i"),
                                 {"i": po.organization_id}).scalar()
    po.currency = cur or "USD"
