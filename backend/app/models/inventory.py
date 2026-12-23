from sqlalchemy import Column, Integer, Float, ForeignKey, DateTime
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.database.session import Base
from app.models.tenancy import TenantOwned


class InventoryProfile(TenantOwned, Base):
    __tablename__ = "inventory_profiles"

    id = Column(Integer, primary_key=True, index=True)
    component_id = Column(Integer, ForeignKey("components.id"), unique=True, nullable=False, index=True)
    current_stock = Column(Float, nullable=False, default=0.0)
    reserved_stock = Column(Float, nullable=False, default=0.0)
    safety_stock = Column(Float, nullable=False, default=0.0)
    daily_consumption = Column(Float, nullable=False, default=0.0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    # Relationships
    component = relationship("Component", back_populates="inventory_profile")
