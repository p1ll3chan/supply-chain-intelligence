"""Regional rules: Indian wording only for Indian organizations; neutral wording elsewhere."""
from decimal import Decimal

import pytest

from app.models.procurement_document import DocumentType
from app.models.tenancy import Organization
from app.regional import GENERIC, rules_for
from app.regional.india import IndiaRules
from app.services.paperwork import generate_document
from tests.test_platform import make_po, world  # noqa: F401  (world is a fixture)

INDIAN_MARKERS = ("GST", "GSTIN", "HSN", "MSMED", "laws of India", "Arbitration and Conciliation Act",
                  "e-way bill", "BIS", "Bengaluru")


def _set_org(db, tenant, **fields):
    org = db.get(Organization, tenant["organization_id"])
    for k, v in fields.items():
        setattr(org, k, v)
    db.commit()


def test_rulebook_is_chosen_by_jurisdiction_then_country():
    assert isinstance(rules_for("IN"), IndiaRules)
    assert isinstance(rules_for(None, "IN-KA"), IndiaRules)
    assert rules_for("DE") is GENERIC and rules_for(None) is GENERIC
    assert rules_for("IN", "DE-BY") is GENERIC          # an explicit jurisdiction wins


@pytest.mark.parametrize("doc_type", [DocumentType.PURCHASE_ORDER, DocumentType.SUPPLY_AGREEMENT,
                                      DocumentType.NDA, DocumentType.RFQ_LETTER])
def test_non_indian_organization_gets_no_indian_law_or_tax(db, tenant, world, doc_type):
    _set_org(db, tenant, country="DE", default_currency="EUR")
    s = world["near"]
    s.gstin, s.udyam_number, s.enterprise_type = "24AABCU9603R1ZM", "UDYAM-GJ-01-0000001", "micro"
    db.commit()
    po = make_po(db, s, world["component"], world["q_near"])
    kwargs = {"purchase_order_id": po.id} if doc_type == DocumentType.PURCHASE_ORDER else {
        "component_id": world["component"].id}
    text = generate_document(db, doc_type, s.id, **kwargs).content
    found = [m for m in INDIAN_MARKERS if m in text]
    assert found == [], f"{doc_type.value} contains Indian wording: {found}"
    if doc_type == DocumentType.SUPPLY_AGREEMENT:
        assert "exclusive of taxes" in text and "the Buyer's registered office" in text


def test_generic_po_uses_tax_id_and_an_explicit_tax_rate(db, tenant, world):
    _set_org(db, tenant, country="DE")
    s = world["near"]
    s.tax_id = "DE123456789"
    db.commit()
    po = make_po(db, s, world["component"], world["q_near"], qty=100)
    plain = generate_document(db, DocumentType.PURCHASE_ORDER, s.id, purchase_order_id=po.id).content
    assert "Tax ID: DE123456789" in plain and "Taxes: charged as applicable" in plain
    assert "| HS code |" in plain
    vat = generate_document(db, DocumentType.PURCHASE_ORDER, s.id, purchase_order_id=po.id,
                            terms={"tax_rate_pct": 19}).content
    tax = po.total_value * Decimal("0.19")
    assert f"Tax @ 19% (est.):  {tax:,.2f}" in vat


def test_indian_organization_keeps_gst_and_msme_rules(db, india, world):
    s = world["near"]
    s.enterprise_type, s.udyam_number = "micro", "UDYAM-GJ-01-0000001"
    db.commit()
    text = generate_document(db, DocumentType.SUPPLY_AGREEMENT, s.id, component_id=world["component"].id,
                             terms={"payment_days": 90}).content
    assert "within 45 days" in text and "MSMED Act" in text and "laws of India" in text


def test_verified_only_exclusion_uses_regional_wording(client, db, tenant, world):
    from app.models.buyer import BuyerProfile
    _set_org(db, tenant, country="US")
    buyer = BuyerProfile(name="Ops", verified_only=True, priorities={})
    db.add(buyer)
    db.commit()
    r = client.get(f"/api/v1/components/{world['component'].id}/recommendations",
                   params={"buyer_profile_id": buyer.id})
    assert r.status_code == 200, r.text            # Tapi Textiles is unverified and gets excluded
    reasons = [x for e in r.json().get("excluded", []) for x in e["reasons"]]
    assert reasons and all("GSTIN" not in x for x in reasons)
    assert "no business registration on file" in reasons
