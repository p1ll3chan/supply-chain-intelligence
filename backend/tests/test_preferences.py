"""Per-organization preferences: validation, permissions, and the code that uses them."""
from datetime import date

import pytest

from app.core.config import get_settings
from app.models.component import Component
from app.models.procurement_document import DocumentType
from app.models.score import SupplierScore
from app.models.tenancy import Organization, Role
from app.services.disruption import _severity
from app.tenancy import preferences
from tests.test_tenant_isolation import QUOTE, member_client

URL = "/api/v1/organizations/current/preferences"


def _put(client, **sections):
    body = client.get(URL).json()
    body.update(sections)
    return client.put(URL, json=body)


def test_defaults_until_changed(client):
    p = client.get(URL).json()
    assert p["scoring_weights"] == preferences.DEFAULT_WEIGHTS
    assert p["risk"] == {"watch_delay_probability": 0.6, "act_after_delay_days": 0.0}
    assert p["ai"]["enabled"] is True and p["procurement"]["default_payment_days"] == 45
    opts = client.get(URL + "/options").json()
    assert get_settings().OPENROUTER_AGENT_MODEL in opts["ai_models"] and "price" in opts["scoring_metrics"]


@pytest.mark.parametrize("sections, needle", [
    ({"scoring_weights": {"price": 50, "quality_score": 40}}, "add up to 100"),
    ({"scoring_weights": {"price": 100, "colour": 0}}, "Unknown scoring metric"),
    ({"scoring_weights": {"price": 120, "quality_score": -20}}, "negative"),
    ({"ai": {"enabled": True, "agent_model": "some/very-expensive-model"}}, "not offered"),
    ({"risk": {"watch_delay_probability": 1.5}}, "watch_delay_probability"),
    ({"surprise": True}, "surprise"),
])
def test_invalid_preferences_are_refused(client, sections, needle):
    r = _put(client, **sections)
    assert r.status_code == 422 and needle in r.text


def test_only_admins_change_preferences_and_each_org_has_its_own(client, tenant):
    assert _put(client, procurement={"default_payment_days": 30}).status_code == 200
    viewer = member_client(tenant["organization_id"], "viewer@example.com", Role.VIEWER)
    assert viewer.get(URL).json()["procurement"]["default_payment_days"] == 30
    assert viewer.put(URL, json=viewer.get(URL).json()).status_code == 403
    viewer.close()
    from tests.test_platform_services import second_org_client
    other, _ = second_org_client()
    assert other.get(URL).json()["procurement"]["default_payment_days"] == 45
    other.close()


def test_scoring_without_weights_uses_the_organizations_weights(client, db):
    weights = {"price": 10, "lead_time_days": 10, "quality_score": 80}
    assert _put(client, scoring_weights=weights).status_code == 200
    comp = Component(component_name="Gear", component_category="x", quantity_required=1, unit="pcs",
                     required_date=date(2027, 1, 1))
    db.add(comp)
    db.commit()
    sid = client.post(f"/api/v1/components/{comp.id}/discover-suppliers").json()[0]["supplier_id"]
    rfq = client.post("/api/v1/rfqs", json={"component_id": comp.id, "supplier_id": sid, "quantity_requested": 1}).json()
    client.post(f"/api/v1/rfqs/{rfq['id']}/response", json=QUOTE)
    r = client.post(f"/api/v1/components/{comp.id}/score-suppliers", json={})
    assert r.status_code == 201, r.text
    assert db.query(SupplierScore).one().weights == {k: float(v) for k, v in weights.items()}


def test_risk_thresholds_change_severity():
    strict, relaxed = preferences.RiskPreferences(), preferences.RiskPreferences(
        act_after_delay_days=2, watch_delay_probability=0.9)
    assert _severity(1.0, None, None, risk=strict) == "act"
    assert _severity(1.0, None, None, risk=relaxed) == "watch"     # a day late is tolerated, still watched
    assert _severity(0.0, 0.7, None, risk=strict) == "watch"
    assert _severity(0.0, 0.7, None, risk=relaxed) == "none"
    assert _severity(0.0, None, {"units_short": 5}, risk=relaxed) == "critical"   # a shortage always is


def test_ai_off_means_offline_fallbacks(client, db, tenant):
    from app.api.routes.rag import _report_llm
    from app.services.agent.agent import default_llm
    from app.services.rag import MockLLMProvider
    from app.tenancy import set_tenant
    assert _put(client, ai={"enabled": False}).status_code == 200
    set_tenant(db, tenant["organization_id"])
    preferences.forget(db)
    prefs = preferences.of(db)
    assert prefs.ai.enabled is False
    assert default_llm(prefs) is None and isinstance(_report_llm(db), MockLLMProvider)


def test_allowed_model_choice_reaches_the_ai_client(client, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "AI_ALLOWED_MODELS", "vendor/cheap-model, vendor/other")
    monkeypatch.setattr(s, "OPENROUTER_API_KEY", "test-key-not-real")
    assert _put(client, ai={"enabled": True, "agent_model": "vendor/cheap-model"}).status_code == 200
    from app.services.ai_client import openrouter_client
    assert openrouter_client("agent", "vendor/cheap-model")[1] == "vendor/cheap-model"
    assert openrouter_client("agent")[1] == s.OPENROUTER_AGENT_MODEL


def test_stored_value_that_stops_validating_falls_back_for_that_section_only():
    stored = {"preferences": {"ai": {"enabled": True, "agent_model": "retired/model"},
                              "procurement": {"default_payment_days": 20}}}
    p = preferences.parse(stored)
    assert p.ai.agent_model is None and p.procurement.default_payment_days == 20


def test_default_payment_days_flow_into_paperwork(client, db, tenant):
    from tests.test_platform import make_component, make_supplier
    from app.services.paperwork import generate_document
    assert _put(client, procurement={"default_payment_days": 60}).status_code == 200
    from app.tenancy import set_tenant
    set_tenant(db, tenant["organization_id"])
    preferences.forget(db)
    s = make_supplier(db, "Acme", "Austin", "Texas", 30.2, -97.7)
    doc = generate_document(db, DocumentType.SUPPLY_AGREEMENT, s.id, component_id=make_component(db).id)
    assert "Payment within 60 days" in doc.content


@pytest.mark.parametrize("field, value, ok", [
    ("country", "QQ", False), ("country", "de", True),
    ("default_currency", "XYZ", False), ("default_currency", "eur", True),
    ("tax_jurisdiction", "IN-KA", True), ("tax_jurisdiction", "ZZ-1", False), ("tax_jurisdiction", "india", False),
])
def test_organization_region_fields_must_be_real_codes(client, field, value, ok):
    r = client.patch("/api/v1/organizations/current", json={field: value})
    assert (r.status_code == 200) is ok, r.text
    if ok:
        assert r.json()[field] == value.upper()
