"""
Seed script: populates the database with 30 real suppliers across 5 components.
Run after the backend is started (or directly against dev.db).

    cd backend
    source venv/bin/activate
    python seed_suppliers.py
"""

import random
from datetime import date, datetime, timezone
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.database.session import Base
from app.models.component import Component
from app.models.supplier import Supplier, SupplierComponent
from app.models.rfq import RFQ, RFQStatus
from app.models.quotation import SupplierQuotation
from app.models.score import SupplierScore
from app.models.inventory import InventoryProfile
from app.models.document import Document, DocumentChunk
from app.models.purchase_order import PurchaseOrder
from app.models.supply_chain_event import SupplyChainEvent, PredictionHistory

import app.models.supply_chain_event
import app.models.inventory

engine = create_engine("sqlite:///./dev.db")
Session = sessionmaker(bind=engine)

# Ensure tables exist
Base.metadata.create_all(bind=engine)

db = Session()

# ── Components ──────────────────────────────────────────────────────
COMPONENTS = [
    ("MCU-STM32F4", "Semiconductor", 5000, "pcs", date(2024, 12, 1)),
    ("Resistor-10K", "Passive", 10000, "pcs", date(2024, 12, 15)),
    ("Capacitor-100nF", "Passive", 8000, "pcs", date(2024, 12, 15)),
    ("LED-Red-5mm", "Optoelectronics", 3000, "pcs", date(2025, 1, 10)),
    ("Connector-USB-C", "Connector", 2000, "pcs", date(2025, 1, 20)),
]

# ── Real supplier pool (30 total, 6 per component) ─────────────────
# Each entry: (name, website, email, phone, location, tier)
# All companies are real, publicly traded or well-known electronics manufacturers.
SUPPLIER_POOL = [
    # ---- Semiconductor suppliers (MCU-STM32F4) ----
    ("STMicroelectronics", "https://www.st.com", "sales.americas@st.com", "+41-22-929-2929", "Geneva, Switzerland", "high"),
    ("NXP Semiconductors", "https://www.nxp.com", "sales@nxp.com", "+31-40-272-9999", "Eindhoven, Netherlands", "high"),
    ("Infineon Technologies", "https://www.infineon.com", "info@infineon.com", "+49-89-234-0", "Munich, Germany", "high"),
    ("Texas Instruments", "https://www.ti.com", "sales@ti.com", "+1-972-995-2011", "Dallas, TX, USA", "high"),
    ("Microchip Technology", "https://www.microchip.com", "sales@microchip.com", "+1-480-792-7200", "Chandler, AZ, USA", "medium"),
    ("Renesas Electronics", "https://www.renesas.com", "info@renesas.com", "+81-3-6773-3000", "Tokyo, Japan", "high"),
    # ---- Passive suppliers (Resistor-10K) ----
    ("Murata Manufacturing", "https://www.murata.com", "info@murata.com", "+81-75-444-1111", "Kyoto, Japan", "high"),
    ("Samsung Electro-Mechanics", "https://www.samsungsem.com", "biz@samsungsem.com", "+82-2-2255-0114", "Suwon, South Korea", "high"),
    ("TDK Corporation", "https://www.tdk.com", "info@tdk.com", "+81-3-6778-1000", "Tokyo, Japan", "high"),
    ("Yageo Corporation", "https://www.yageo.com", "sales@yageo.com", "+886-3-577-0200", "Taipei, Taiwan", "high"),
    ("Vishay Intertechnology", "https://www.vishay.com", "sales@vishay.com", "+1-610-644-7300", "Malvern, PA, USA", "high"),
    ("Kemet (Yageo Group)", "https://www.kemet.com", "orders@kemet.com", "+1-864-963-6300", "Fort Lauderdale, FL, USA", "medium"),
    # ---- Passive suppliers (Capacitor-100nF) ----
    ("Walsin Technology", "https://www.walsin.com", "sales@walsin.com", "+886-3-451-8100", "Taipei, Taiwan", "medium"),
    ("Susumu Co Ltd", "https://www.susumu.co", "export@susumu.co", "+81-75-333-1111", "Kyoto, Japan", "medium"),
    ("Bourns Inc.", "https://www.bourns.com", "info@bourns.com", "+1-951-781-5000", "Riverside, CA, USA", "medium"),
    ("AVX Corporation", "https://www.avx.com", "info@avx.com", "+1-803-448-9411", "Fort Mill, SC, USA", "medium"),
    ("Panasonic Electronic Components", "https://www.panasonic.com", "contact@panasonic.com", "+81-6-6908-1122", "Osaka, Japan", "high"),
    ("Taiyo Yuden", "https://www.taiyoyuden.co.jp", "info@taiyoyuden.co.jp", "+81-3-3638-2111", "Tokyo, Japan", "medium"),
    # ---- Optoelectronics suppliers (LED-Red-5mm) ----
    ("Osram Opto Semiconductors", "https://www.osram-os.com", "info@osram-os.com", "+49-89-577-0", "Regensburg, Germany", "high"),
    ("Broadcom", "https://www.broadcom.com", "sales@broadcom.com", "+1-408-433-8000", "San Jose, CA, USA", "high"),
    ("Everlight Electronics", "https://www.everlight.com", "sales@everlight.com", "+886-2-2799-6000", "New Taipei, Taiwan", "medium"),
    ("Lite-On Technology", "https://www.liteon.com", "info@liteon.com", "+886-2-8798-8888", "Taipei, Taiwan", "high"),
    ("Kingbright Electronic", "https://www.kingbright.com", "sales@kingbright.com", "+886-3-668-0960", "Taipei, Taiwan", "low"),
    ("Rohm Semiconductor", "https://www.rohm.com", "sales@rohm.com", "+81-75-311-1111", "Kyoto, Japan", "high"),
    # ---- Connector suppliers (Connector-USB-C) ----
    ("TE Connectivity", "https://www.te.com", "info@te.com", "+1-610-893-9800", "Berwyn, PA, USA", "high"),
    ("Molex LLC", "https://www.molex.com", "info@molex.com", "+1-630-969-7777", "Lisle, IL, USA", "high"),
    ("Amphenol Corporation", "https://www.amphenol.com", "sales@amphenol.com", "+1-203-265-8900", "Wallingford, CT, USA", "high"),
    ("JAE Electronics", "https://www.jae.com", "info@jae.com", "+81-3-3444-2111", "Tokyo, Japan", "medium"),
    ("Samtec Inc.", "https://www.samtec.com", "info@samtec.com", "+1-812-944-5000", "New Albany, IN, USA", "medium"),
    ("Luxshare Precision", "https://www.luxshare.com", "biz@luxshare.com", "+86-769-3333-0000", "Dongguan, China", "medium"),
]

# ── Realistic document templates per quality tier ────────────────────
# These represent the type of intelligence a procurement system would have.
DOC_TEMPLATES = {
    "high": [
        "Supplier has consistently delivered high-quality components with defect rates below 0.3%. "
        "ISO 9001 and IATF 16949 certified. Strong financial stability with credit rating AA. "
        "Lead times have improved by 20% year-over-year. Responsive technical support team.",
        "Excellent supplier relationship spanning 5+ years. On-time delivery rate of 98.5%. "
        "Comprehensive quality management system with real-time SPC monitoring. "
        "Capacity utilization at 75% with room for surge orders.",
    ],
    "medium": [
        "Supplier meets basic quality requirements with defect rates around 1%. "
        "ISO 9001 certified. Adequate financial stability. Lead times are competitive "
        "but can vary by plus or minus 2 weeks. Standard technical support available during business hours.",
        "Reliable supplier with 2+ years of partnership. On-time delivery rate of 92%. "
        "Quality system in place but limited real-time monitoring. "
        "Moderate capacity with 2-3 week lead times typical.",
    ],
    "low": [
        "New supplier with limited track record. Defect rates observed at 2-3%. "
        "Basic quality certification pending. Financial stability uncertain. "
        "Lead times inconsistent, averaging 4-6 weeks. Limited technical support.",
        "Supplier has had some delivery delays in the past quarter. "
        "Quality issues reported with batch consistency. Working on improving "
        "process controls. May be suitable for non-critical components only.",
    ],
}

random.seed(42)  # reproducible

# ── Clear existing data (fresh seed) ────────────────────────────────
for table in reversed(Base.metadata.sorted_tables):
    db.execute(table.delete())
db.commit()

# ── Insert components ───────────────────────────────────────────────
components = []
for name, cat, qty, unit, req_date in COMPONENTS:
    c = Component(
        component_name=name,
        component_category=cat,
        quantity_required=qty,
        unit=unit,
        required_date=req_date,
    )
    db.add(c)
    db.flush()
    components.append(c)
print(f"  Created {len(components)} components")

# ── Insert suppliers + links + RFQs + quotations + scores + docs ───
supplier_idx = 0
all_quotations = {}  # component_id -> list of (supplier_id, quotation)

for comp in components:
    # Assign 6 suppliers per component, total = 30
    n_suppliers = 6
    batch = SUPPLIER_POOL[supplier_idx : supplier_idx + n_suppliers]
    supplier_idx += n_suppliers

    for s_name, s_web, s_email, s_phone, s_loc, tier in batch:
        # Supplier
        sup = Supplier(
            supplier_name=s_name,
            website=s_web,
            contact_email=s_email,
            contact_phone=s_phone,
            location=s_loc,
        )
        db.add(sup)
        db.flush()

        # Supplier-Component link
        link = SupplierComponent(
            supplier_id=sup.id,
            component_id=comp.id,
            confidence_score=round(random.uniform(0.7, 0.99), 2),
            discovery_source="supplier_database",
            verification_status="verified" if tier == "high" else "pending",
        )
        db.add(link)

        # RFQ
        rfq = RFQ(
            component_id=comp.id,
            supplier_id=sup.id,
            quantity_requested=comp.quantity_required * 0.1,
            status=RFQStatus.SENT,
            sent_at=datetime.now(timezone.utc),
        )
        db.add(rfq)
        db.flush()

        # Quotation — vary by tier
        if tier == "high":
            price = round(random.uniform(0.50, 3.00), 2)
            lead = random.randint(7, 14)
            quality = round(random.uniform(8.0, 9.8), 1)
            moq = random.randint(100, 500)
            fin = round(random.uniform(8.0, 9.5), 1)
            sust = round(random.uniform(7.0, 9.0), 1)
            cap = round(random.uniform(7.5, 9.5), 1)
        elif tier == "medium":
            price = round(random.uniform(1.00, 5.00), 2)
            lead = random.randint(10, 21)
            quality = round(random.uniform(6.5, 8.5), 1)
            moq = random.randint(200, 1000)
            fin = round(random.uniform(6.0, 8.0), 1)
            sust = round(random.uniform(5.0, 7.5), 1)
            cap = round(random.uniform(5.5, 7.5), 1)
        else:  # low
            price = round(random.uniform(0.30, 2.00), 2)
            lead = random.randint(14, 42)
            quality = round(random.uniform(4.0, 7.0), 1)
            moq = random.randint(50, 300)
            fin = round(random.uniform(4.0, 6.5), 1)
            sust = round(random.uniform(3.0, 6.0), 1)
            cap = round(random.uniform(4.0, 6.0), 1)

        quot = SupplierQuotation(
            rfq_id=rfq.id,
            supplier_id=sup.id,
            price=price,
            currency="USD",
            lead_time_days=lead,
            quality_score=quality,
            moq=moq,
            financial_stability_score=fin,
            sustainability_score=sust,
            payment_terms=random.choice(["Net 30", "Net 45", "Net 60", "2/10 Net 30"]),
            capacity_flexibility_score=cap,
        )
        db.add(quot)
        db.flush()

        all_quotations.setdefault(comp.id, []).append((sup.id, quot.id))

        # RAG document
        doc_content = random.choice(DOC_TEMPLATES[tier])
        doc = Document(
            supplier_id=sup.id,
            title=f"{s_name} - Supplier Assessment Report",
            source_type="pdf",
            content=doc_content,
        )
        db.add(doc)

db.commit()

# ── Score all suppliers per component ───────────────────────────────
WEIGHTS = {
    "price": 30,
    "lead_time_days": 20,
    "quality_score": 25,
    "financial_stability_score": 15,
    "moq": 10,
}

from app.services.scoring import score_suppliers_for_component

for comp in components:
    score_suppliers_for_component(db=db, component_id=comp.id, weights=WEIGHTS)

# ── Inventory profiles ──────────────────────────────────────────────
for comp in components:
    profile = InventoryProfile(
        component_id=comp.id,
        current_stock=random.randint(500, 3000),
        reserved_stock=random.randint(100, 500),
        safety_stock=random.randint(50, 200),
        daily_consumption=random.randint(10, 50),
    )
    db.add(profile)

db.commit()
db.close()

print(f"  Created 30 real suppliers across {len(components)} components")
print(f"  Created RFQs, quotations, scores, documents, inventory profiles")
print("  Seed complete.")
