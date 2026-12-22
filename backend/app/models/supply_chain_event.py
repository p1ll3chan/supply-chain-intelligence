from sqlalchemy import Column, Integer, Float, ForeignKey, DateTime, String, Enum as SQLEnum, JSON, Boolean
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
import enum
from app.database.session import Base
from app.models.tenancy import TenantOwned


class EventType(str, enum.Enum):
    PRODUCTION_PROGRESS_UPDATED = "PRODUCTION_PROGRESS_UPDATED"
    SUPPLIER_DELAY = "SUPPLIER_DELAY"
    QUALITY_FAILURE = "QUALITY_FAILURE"
    SHIPMENT_DISPATCHED = "SHIPMENT_DISPATCHED"
    TRANSIT_DELAY = "TRANSIT_DELAY"
    WAREHOUSE_DELAY = "WAREHOUSE_DELAY"


class SupplyChainEvent(TenantOwned, Base):
    __tablename__ = "supply_chain_events"

    id = Column(Integer, primary_key=True, index=True)
    purchase_order_id = Column(Integer, ForeignKey("purchase_orders.id"), nullable=False, index=True)
    event_type = Column(SQLEnum(EventType), nullable=False)
    event_timestamp = Column(DateTime(timezone=True), nullable=False)
    payload = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    purchase_order = relationship("PurchaseOrder", back_populates="events")
    prediction_history_entries = relationship("PredictionHistory", back_populates="triggering_event")


class PredictionHistory(TenantOwned, Base):
    __tablename__ = "prediction_history"

    id = Column(Integer, primary_key=True, index=True)
    purchase_order_id = Column(Integer, ForeignKey("purchase_orders.id"), nullable=False, index=True)
    predicted_arrival_date = Column(DateTime(timezone=True), nullable=False)
    predicted_days_remaining = Column(Float, nullable=False)
    delay_probability = Column(Float, nullable=False)
    risk_level = Column(String, nullable=False)
    is_predicted_late = Column(Boolean, nullable=False)
    triggering_event_id = Column(Integer, ForeignKey("supply_chain_events.id"), nullable=True)
    model_info = Column(JSON, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    purchase_order = relationship("PurchaseOrder", back_populates="prediction_history")
    triggering_event = relationship("SupplyChainEvent", back_populates="prediction_history_entries")
