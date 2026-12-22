from sqlalchemy import Column, Integer, Float, ForeignKey, DateTime, JSON
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from app.database.session import Base
from app.models.tenancy import TenantOwned


class SupplierScore(TenantOwned, Base):
    __tablename__ = "supplier_scores"

    id = Column(Integer, primary_key=True, index=True)
    component_id = Column(Integer, ForeignKey("components.id"), nullable=False)
    supplier_id = Column(Integer, ForeignKey("suppliers.id"), nullable=False)
    weights = Column(JSON, nullable=False)
    normalized_scores = Column(JSON, nullable=False)
    final_score = Column(Float, nullable=False)
    calculated_at = Column(DateTime(timezone=True), server_default=func.now())

    # Relationships
    component = relationship("Component", back_populates="scores")
    supplier = relationship("Supplier", back_populates="scores")
