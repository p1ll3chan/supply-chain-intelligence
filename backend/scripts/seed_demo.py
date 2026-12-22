"""
Build a fresh demo database with a realistic scenario to click through in /docs.

Scenario: a garment maker in Bengaluru needs cotton fabric. Suppliers are discovered,
two have quoted, one order is on the road with live GPS pings, and it is running late.

Usage (from backend/):
    DATABASE_URL=sqlite:///./demo.db OPENAI_API_KEY= TAVILY_API_KEY= python scripts/seed_demo.py
"""
import os
import sys
from datetime import date, datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.core.config import get_settings  # noqa: E402

if not get_settings().DATABASE_URL.endswith("demo.db"):
    sys.exit("Refusing to run: set DATABASE_URL=sqlite:///./demo.db so your real data is untouched.")

import app.main  # noqa: E402,F401  (registers all models)
from app.database.session import Base, SessionLocal, engine  # noqa: E402
from app.models.buyer import BuyerProfile  # noqa: E402
from app.models.component import Component  # noqa: E402
from app.models.inventory import InventoryProfile  # noqa: E402
from app.models.purchase_order import POStatus, PurchaseOrder  # noqa: E402
from app.models.quotation import SupplierQuotation  # noqa: E402
from app.models.rfq import RFQ, RFQStatus  # noqa: E402
from app.models.supplier import Supplier  # noqa: E402
from app.models.supply_chain_event import PredictionHistory  # noqa: E402
from app.services import ai_providers  # noqa: E402
from app.services.document_ingestion import ingest_document  # noqa: E402
from app.services.embedding import generate_embeddings  # noqa: E402
from app.services.sourcing.service import SourcingService  # noqa: E402
from app.services.tracking import create_shipment, record_ping  # noqa: E402
from app.database import migrate  # noqa: E402
from app.models.tenancy import Organization  # noqa: E402
from sqlalchemy import text  # noqa: E402

# Rebuild demo.db through the migrations, so it has the same schema and history as any database.
Base.metadata.drop_all(bind=engine)
with engine.begin() as conn:
    conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
migrate.upgrade_to_head(engine)
db = SessionLocal()
now = datetime.now(timezone.utc)
demo_org = Organization(name="Asha Garments Pvt Ltd (demo)", slug="asha-garments-demo", country="IN",
                        default_currency="INR", timezone="Asia/Kolkata", tax_jurisdiction="IN-KA")
db.add(demo_org)
db.commit()

fabric = Component(component_name="Cotton Fabric 180 GSM", component_category="Textiles", industry="Apparel",
                   quantity_required=5000, unit="metre", required_date=date.today() + timedelta(days=21),
                   hsn_code="5208", description="Combed cotton, reactive dyed",
                   specifications={"GSM": 180, "width": "58 in", "shrinkage": "< 3%"})
boxes = Component(component_name="Corrugated Boxes 5 Ply", component_category="Packaging", industry="Apparel",
                  quantity_required=8000, unit="piece", required_date=date.today() + timedelta(days=30),
                  hsn_code="4819")
db.add_all([fabric, boxes])
db.add(BuyerProfile(
    name="Asha Rao", company_name="Asha Garments Pvt Ltd", industry="Apparel",
    delivery_address="Plot 12, Peenya Industrial Area, Bengaluru 560058", delivery_city="Bengaluru",
    delivery_state="Karnataka", delivery_latitude=12.9716, delivery_longitude=77.5946,
    priorities={"cost": 0.3, "speed": 0.2, "quality": 0.25, "reliability": 0.15, "proximity": 0.1,
                "sustainability": 0.0},
    required_certifications=["OEKO-TEX"], prefer_msme=True,
    requirements_notes="Export orders for EU buyers: need OEKO-TEX certified fabric and consistent shade."))
db.commit()

# Discover suppliers (demo provider + catalog), then add a second, real-looking local mill
SourcingService().discover_for_component(db, fabric.id)
SourcingService().discover_for_component(db, boxes.id)
mill = Supplier(supplier_name="Noyyal Cotton Mills (demo)", city="Erode", state="Tamil Nadu",
                location="Erode, Tamil Nadu", latitude=11.341, longitude=77.7172, enterprise_type="small",
                business_type="manufacturer", certifications=["OEKO-TEX", "ISO 9001"], industries=["Textiles"],
                source="manual", contact_email="sales@noyyal.example.in")
db.add(mill)
db.commit()
from app.models.supplier import SupplierComponent  # noqa: E402
db.add(SupplierComponent(supplier_id=mill.id, component_id=fabric.id, confidence_score=0.8,
                         discovery_source="manual", verification_status="pending"))
db.commit()

tiruppur = db.query(Supplier).filter(Supplier.supplier_name == "Demo Fabrics Tiruppur").one()

# A document with risk language, so RAG evidence and risk flags show up in rankings
doc = ingest_document(db, mill.id, "Trade news: Erode power-loom cluster", "news",
                      "Several mills in the Erode cluster reported a strike by loom workers in October, "
                      "causing delayed shipments for two weeks. Noyyal Cotton Mills resumed full output.", None)
generate_embeddings(db, ai_providers.embedding(), doc.id)


def quote(supplier, price, lead, quality):
    rfq = RFQ(component_id=fabric.id, supplier_id=supplier.id, quantity_requested=5000, status=RFQStatus.SENT)
    db.add(rfq)
    db.commit()
    q = SupplierQuotation(rfq_id=rfq.id, supplier_id=supplier.id, price=price, currency="INR", lead_time_days=lead,
                          quality_score=quality, moq=500, financial_stability_score=7, sustainability_score=6,
                          payment_terms="Net 45", capacity_flexibility_score=7)
    db.add(q)
    db.commit()
    return q


q_tiruppur = quote(tiruppur, 145.0, 10, 8.5)
quote(mill, 138.0, 14, 8.0)

# An order already on the road from Tiruppur, required in 3 days, predicted 4 days late
po = PurchaseOrder(po_number="PO-DEMO-0001", component_id=fabric.id, supplier_id=tiruppur.id,
                   quotation_id=q_tiruppur.id, quantity=5000, unit_price=145.0, total_value=725000.0,
                   required_inventory_date=now + timedelta(days=3), status=POStatus.IN_PROGRESS)
db.add(po)
db.commit()
db.add(PredictionHistory(purchase_order_id=po.id, predicted_arrival_date=now + timedelta(days=7),
                         predicted_days_remaining=7, delay_probability=0.78, risk_level="high",
                         is_predicted_late=True, model_info={"data_label": "SYNTHETIC DATA"}))
db.add(InventoryProfile(component_id=fabric.id, current_stock=1500, reserved_stock=200, safety_stock=300,
                        daily_consumption=250))
db.commit()

shipment = create_shipment(db, po.id, vehicle_number="TN39 AB 1234", carrier="Demo Roadways",
                           destination_name="Peenya, Bengaluru", destination_latitude=12.9716,
                           destination_longitude=77.5946)
# Moving, then parked near Hosur for 7+ hours -> stall -> TRANSIT_DELAY event
for hours_ago, lat, lon in [(14, 11.1085, 77.3411), (11, 11.65, 77.70), (8, 12.30, 77.85),
                            (4, 12.3005, 77.8502), (1, 12.3006, 77.8501)]:
    record_ping(db, shipment, lat, lon, recorded_at=now - timedelta(hours=hours_ago), source="gps_device")

# Until tenant scoping lands (Phase 3) new rows are not stamped automatically; assign them here.
for table in Base.metadata.sorted_tables:
    if "organization_id" in table.c and table.name not in ("organization_memberships", "organization_invitations"):
        db.execute(table.update().where(table.c.organization_id.is_(None)).values(organization_id=demo_org.id))
db.commit()

print(f"""
Demo data ready in demo.db
  Components:   {fabric.id} = {fabric.component_name}, {boxes.id} = {boxes.component_name}
  Organization: {demo_org.id} = {demo_org.name}
  Buyer:        1 = Asha Garments (needs OEKO-TEX, prefers MSMEs, delivers to Bengaluru)
  Suppliers:    {db.query(Supplier).count()} (Tiruppur id={tiruppur.id}, Erode mill id={mill.id})
  Order:        {po.id} = {po.po_number}, on the road, shipment {shipment.id} status {shipment.status.value}
""")
