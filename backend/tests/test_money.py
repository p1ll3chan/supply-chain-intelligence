"""Money: exact amounts, currencies that stay with the PO, exchange-rate snapshots."""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from app.core.money import CurrencyError, line_total, normalize_currency, round_money, to_decimal
from app.models.component import Component
from app.models.purchase_order import PurchaseOrder
from app.models.quotation import SupplierQuotation
from app.models.tenancy import Organization, Role
from tests.test_tenant_isolation import QUOTE, member_client

TODAY = date.today()


# --- helpers in app.core.money ------------------------------------------------------------

def test_amounts_round_to_each_currencys_minor_unit():
    assert line_total(3, Decimal("0.1"), "USD") == Decimal("0.30")          # float would be 0.30000000000000004
    assert line_total(1, Decimal("1000.5"), "JPY") == Decimal("1001")       # no minor unit
    assert round_money(Decimal("1.0005"), "KWD") == Decimal("1.001")         # three decimals
    assert round_money(Decimal("2.675"), "USD") == Decimal("2.68")           # half-up, unlike float round()


def test_floats_convert_by_their_shortest_form_and_codes_are_checked():
    assert to_decimal(5.1) == Decimal("5.1")
    assert normalize_currency(" inr ") == "INR"
    for bad in ("XYZ", "US", "", None, "usd1"):
        with pytest.raises(CurrencyError):
            normalize_currency(bad)


# --- purchase orders ------------------------------------------------------------------------

def _po(client, db, *, price=QUOTE["price"], currency="USD", quantity=10):
    comp = Component(component_name="Gear", component_category="x", quantity_required=quantity, unit="pcs",
                     required_date=date(2027, 1, 1))
    db.add(comp)
    db.commit()
    sid = client.post(f"/api/v1/components/{comp.id}/discover-suppliers").json()[0]["supplier_id"]
    rfq = client.post("/api/v1/rfqs", json={"component_id": comp.id, "supplier_id": sid,
                                            "quantity_requested": quantity}).json()
    client.post(f"/api/v1/rfqs/{rfq['id']}/send")
    quote = {**QUOTE, "price": price, "currency": currency}
    q = client.post(f"/api/v1/rfqs/{rfq['id']}/response", json=quote)
    assert q.status_code == 201, q.text
    r = client.post("/api/v1/purchase-orders", json={
        "component_id": comp.id, "supplier_id": sid, "quotation_id": q.json()["id"], "quantity": quantity,
        "unit_price": str(price), "required_inventory_date": "2027-01-01T00:00:00Z"})
    assert r.status_code == 201, r.text
    return r.json()


def _rate(client, base, quote, rate, day=TODAY):
    r = client.post("/api/v1/exchange-rates", json={"base_currency": base, "quote_currency": quote,
                                                    "rate": rate, "effective_date": day.isoformat()})
    assert r.status_code == 201, r.text
    return r.json()


def test_po_total_is_exact_and_stored_as_decimal(client, db):
    po = _po(client, db, price="0.1", quantity=3)
    assert po["total_value"] == 0.3 and po["currency"] == "USD"
    row = db.get(PurchaseOrder, po["id"])
    db.refresh(row)
    assert isinstance(row.total_value, Decimal) and row.total_value == Decimal("0.3")


def test_po_keeps_its_currency_when_quotation_or_organization_changes(client, db, tenant):
    po = _po(client, db, currency="EUR")
    assert po["currency"] == "EUR"
    db.query(SupplierQuotation).update({SupplierQuotation.currency: "GBP"})
    db.get(Organization, tenant["organization_id"]).default_currency = "INR"
    db.commit()
    assert client.get(f"/api/v1/purchase-orders/{po['id']}").json()["currency"] == "EUR"


def test_quotation_currency_defaults_to_the_organization_and_must_be_iso(client, db, tenant):
    db.get(Organization, tenant["organization_id"]).default_currency = "INR"
    db.commit()
    comp = Component(component_name="Nut", component_category="x", quantity_required=1, unit="pcs",
                     required_date=date(2027, 1, 1))
    db.add(comp)
    db.commit()
    sid = client.post(f"/api/v1/components/{comp.id}/discover-suppliers").json()[0]["supplier_id"]
    rfq = client.post("/api/v1/rfqs", json={"component_id": comp.id, "supplier_id": sid, "quantity_requested": 1}).json()
    no_currency = {k: v for k, v in QUOTE.items() if k != "currency"}
    assert client.post(f"/api/v1/rfqs/{rfq['id']}/response", json=no_currency).json()["currency"] == "INR"
    assert client.post(f"/api/v1/rfqs/{rfq['id']}/response", json={**QUOTE, "currency": "XYZ"}).status_code == 422
    assert client.post(f"/api/v1/rfqs/{rfq['id']}/response", json={**QUOTE, "currency": "eur"}).json()["currency"] == "EUR"


def test_po_snapshots_the_rate_and_later_rates_never_change_it(client, db):
    _rate(client, "EUR", "USD", "1.10", TODAY - timedelta(days=3))
    first = _po(client, db, price="12.50", currency="EUR", quantity=8)          # 100.00 EUR
    assert (first["org_currency"], first["fx_rate"], first["total_value_org"]) == ("USD", 1.1, 110.0)
    assert first["fx_rate_date"] == (TODAY - timedelta(days=3)).isoformat()

    _rate(client, "EUR", "USD", "1.20")                                         # a newer rate
    assert client.get(f"/api/v1/purchase-orders/{first['id']}").json()["total_value_org"] == 110.0
    second = _po(client, db, price="12.50", currency="EUR", quantity=8)
    assert second["total_value_org"] == 120.0

    rate_id = client.get("/api/v1/exchange-rates").json()[0]["id"]
    assert client.delete(f"/api/v1/exchange-rates/{rate_id}").status_code == 204
    assert client.get(f"/api/v1/purchase-orders/{second['id']}").json()["total_value_org"] == 120.0


def test_inverse_rate_is_used_and_missing_rate_leaves_snapshot_empty(client, db):
    none = _po(client, db, price="100", currency="JPY", quantity=1)
    assert none["fx_rate"] is None and none["total_value_org"] is None and none["org_currency"] == "USD"
    _rate(client, "USD", "JPY", "150")
    po = _po(client, db, price="300", currency="JPY", quantity=1)
    assert po["fx_rate"] == pytest.approx(1 / 150, abs=1e-10) and po["total_value_org"] == 2.0   # 10 places
    conv = client.get("/api/v1/exchange-rates/convert", params={"base": "jpy"}).json()
    assert conv["quote_currency"] == "USD" and Decimal(str(conv["rate"])) == Decimal("0.0066666667")


def test_rates_are_validated_unique_and_admin_only(client, tenant):
    bad = [{"base_currency": "USD", "quote_currency": "USD", "rate": 1, "effective_date": "2027-01-01"},
           {"base_currency": "USD", "quote_currency": "EUR", "rate": 0, "effective_date": "2027-01-01"},
           {"base_currency": "USD", "quote_currency": "ABC", "rate": 1, "effective_date": "2027-01-01"}]
    for body in bad:
        assert client.post("/api/v1/exchange-rates", json=body).status_code == 422
    _rate(client, "USD", "EUR", "0.9")
    dup = client.post("/api/v1/exchange-rates", json={"base_currency": "USD", "quote_currency": "EUR",
                                                      "rate": "0.91", "effective_date": TODAY.isoformat()})
    assert dup.status_code == 409
    buyer = member_client(tenant["organization_id"], "buyer@example.com", Role.PROCUREMENT_MANAGER)
    assert len(buyer.get("/api/v1/exchange-rates").json()) == 1                 # can read
    assert buyer.post("/api/v1/exchange-rates", json={"base_currency": "USD", "quote_currency": "GBP",
                                                      "rate": "0.8", "effective_date": "2027-01-01"}).status_code == 403
    buyer.close()


def test_rates_belong_to_one_organization(client):
    from tests.test_platform_services import second_org_client
    _rate(client, "USD", "EUR", "0.9")
    other, _ = second_org_client()
    assert other.get("/api/v1/exchange-rates").json() == []
    mine = client.get("/api/v1/exchange-rates").json()[0]["id"]
    assert other.delete(f"/api/v1/exchange-rates/{mine}").status_code == 404
    other.close()


def test_scoring_converts_mixed_currencies_or_says_which_rate_is_missing(client, db):
    comp = Component(component_name="Bolt", component_category="x", quantity_required=10, unit="pcs",
                     required_date=date(2027, 1, 1))
    db.add(comp)
    db.commit()
    suppliers = [s["supplier_id"] for s in client.post(f"/api/v1/components/{comp.id}/discover-suppliers").json()[:2]]
    for sid, (price, cur) in zip(suppliers, [("10", "USD"), ("8", "EUR")]):
        rfq = client.post("/api/v1/rfqs", json={"component_id": comp.id, "supplier_id": sid, "quantity_requested": 10}).json()
        client.post(f"/api/v1/rfqs/{rfq['id']}/response", json={**QUOTE, "price": price, "currency": cur})
    weights = {"weights": {"price": 100}}
    r = client.post(f"/api/v1/components/{comp.id}/score-suppliers", json=weights)
    assert r.status_code == 400 and "EUR to USD" in r.json()["detail"]
    _rate(client, "EUR", "USD", "1.5")          # 8 EUR = 12 USD: the USD quote is now cheaper
    ranked = client.post(f"/api/v1/components/{comp.id}/score-suppliers", json=weights).json()
    best = max(ranked, key=lambda s: s["final_score"])
    assert best["supplier_id"] == suppliers[0]
