from sqlalchemy import Column, Integer, String, Float, DateTime, ForeignKey, Enum as SQLEnum
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
import enum
from app.database.session import Base


class TransportMode(str, enum.Enum):
    ROAD = "ROAD"
    RAIL = "RAIL"
    AIR = "AIR"
    SEA = "SEA"


class ShipmentStatus(str, enum.Enum):
    PENDING = "PENDING"
    IN_TRANSIT = "IN_TRANSIT"
    STALLED = "STALLED"
    ARRIVED = "ARRIVED"


class Shipment(Base):
    __tablename__ = "shipments"

    id = Column(Integer, primary_key=True, index=True)
    purchase_order_id = Column(Integer, ForeignKey("purchase_orders.id"), nullable=False, unique=True, index=True)
    carrier = Column(String, nullable=True)
    tracking_number = Column(String, nullable=True)
    vehicle_number = Column(String, nullable=True)
    mode = Column(SQLEnum(TransportMode), nullable=False, default=TransportMode.ROAD)
    status = Column(SQLEnum(ShipmentStatus), nullable=False, default=ShipmentStatus.PENDING)

    origin_name = Column(String, nullable=True)
    origin_latitude = Column(Float, nullable=False)
    origin_longitude = Column(Float, nullable=False)
    destination_name = Column(String, nullable=True)
    destination_latitude = Column(Float, nullable=False)
    destination_longitude = Column(Float, nullable=False)

    dispatched_at = Column(DateTime(timezone=True), nullable=True)
    arrived_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    pings = relationship("LocationPing", back_populates="shipment",
                         order_by="LocationPing.recorded_at", cascade="all, delete-orphan")


class LocationPing(Base):
    __tablename__ = "location_pings"

    id = Column(Integer, primary_key=True, index=True)
    shipment_id = Column(Integer, ForeignKey("shipments.id"), nullable=False, index=True)
    latitude = Column(Float, nullable=False)
    longitude = Column(Float, nullable=False)
    speed_kmph = Column(Float, nullable=True)
    source = Column(String, nullable=True)     # gps_device, driver_app, carrier_api, manual
    recorded_at = Column(DateTime(timezone=True), nullable=False)

    shipment = relationship("Shipment", back_populates="pings")
