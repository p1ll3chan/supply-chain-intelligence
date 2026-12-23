"""
Order Assistant backend behaviour: the agent still works when the AI provider is down, and
ordering drafts a real purchase-order email (not an agreement review) that waits for approval.
"""
from decimal import Decimal

import pytest
from app.models.procurement_document import CommunicationMessage, MessageStatus
from app.models.purchase_order import POStatus
from app.services.agent.agent import ProcurementAgent, ToolCallingLLM
from tests.test_platform import make_po, world  # noqa: F401  (world is a fixture)


class OutOfCredits(Exception):
    status_code = 429
    body = {"type": "insufficient_quota"}


class DownLLM(ToolCallingLLM):
    def step(self, messages, tools):
        raise OutOfCredits("You have no credits remaining.")


class FailsAfterOneTool(ToolCallingLLM):
    """Calls a tool once, then the provider dies."""

    def __init__(self):
        self.calls = 0

    def step(self, messages, tools):
        self.calls += 1
        if self.calls == 1:
            return {"content": None, "tool_calls": [
                {"id": "c1", "name": "discover_suppliers", "arguments": {"component_id": 1}}]}
        raise OutOfCredits("gone")


def test_agent_falls_back_to_playbook_when_ai_is_unavailable(db, world):
    po = make_po(db, world["near"], world["component"], world["q_near"], status=POStatus.PLACED)
    run = ProcurementAgent(db, llm=DownLLM()).run(
        "Prepare the purchase order document and email it to the supplier",
        {"supplier_id": world["near"].id, "component_id": world["component"].id, "purchase_order_id": po.id})

    assert run.status == "completed" and run.mode == "playbook"
    assert run.steps[0]["tool"] == "fallback"
    assert "out of credits" in run.steps[0]["result"]["note"]
    assert [s["tool"] for s in run.steps[1:]] == ["draft_document", "draft_message"]


def test_no_fallback_once_the_model_has_acted(db, world):
    run = ProcurementAgent(db, llm=FailsAfterOneTool()).run(
        "Find suppliers", {"component_id": world["component"].id})
    # Re-running a playbook here could repeat what the model already did
    assert run.status == "failed" and run.mode == "llm"
    assert [s["tool"] for s in run.steps] == ["discover_suppliers"]


def test_order_email_is_about_the_order_and_waits_for_approval(db, world):
    po = make_po(db, world["near"], world["component"], world["q_near"], status=POStatus.PLACED)
    run = ProcurementAgent(db).run(
        "Prepare the purchase order document and email it to the supplier",
        {"supplier_id": world["near"].id, "component_id": world["component"].id, "purchase_order_id": po.id})

    assert run.status == "completed"
    msg = db.query(CommunicationMessage).filter_by(purchase_order_id=po.id).one()
    assert msg.status == MessageStatus.DRAFT
    assert msg.subject == f"Purchase order {po.po_number}"
    assert po.po_number in msg.body and "confirm acceptance" in msg.body
    assert "Agreement" not in msg.subject


def test_order_email_flow_through_api(client, db, world):
    po = make_po(db, world["near"], world["component"], world["q_near"], status=POStatus.PLACED)
    r = client.post("/api/v1/agent/runs", json={
        "goal": "Prepare the purchase order document and email it to the supplier",
        "context": {"supplier_id": world["near"].id, "component_id": world["component"].id,
                    "purchase_order_id": po.id}})
    assert r.status_code == 201, r.text

    msg = client.get(f"/api/v1/messages?purchase_order_id={po.id}").json()[0]
    assert client.post(f"/api/v1/messages/{msg['id']}/send").status_code == 400   # not approved yet
    assert client.post(f"/api/v1/messages/{msg['id']}/approve", json={}).json()["status"] == "APPROVED"
    sent = client.post(f"/api/v1/messages/{msg['id']}/send").json()
    assert sent["status"] == "SENT" and sent["sent_at"]


# ---------------------------------------------------------------- GST on the purchase order
from app.models.procurement_document import DocumentType  # noqa: E402
from app.services.paperwork import generate_document, gst_rate_for  # noqa: E402


class TestGstRate:
    def test_rate_comes_from_hsn_code(self):
        assert gst_rate_for("5208", {}) == 5.0          # woven cotton fabric
        assert gst_rate_for("52083190", {}) == 5.0      # 8-digit code, longest prefix wins
        assert gst_rate_for("8542.31", {}) == 18.0      # ICs, with a dot
        assert gst_rate_for("8533", {}) == 18.0         # resistors

    def test_explicit_rate_in_terms_wins(self):
        assert gst_rate_for("5208", {"gst_rate_pct": 12}) == 12.0

    def test_unknown_or_missing_code_gets_no_guess(self):
        assert gst_rate_for("4819", {}) is None         # not in the table: not estimated
        assert gst_rate_for(None, {}) is None
        assert gst_rate_for("52", {}) is None           # too short to match a heading


@pytest.mark.usefixtures("india")
def test_fabric_purchase_order_uses_5_percent(db, world):
    po = make_po(db, world["near"], world["component"], world["q_near"], status=POStatus.PLACED, qty=1000)
    doc = generate_document(db, DocumentType.PURCHASE_ORDER, world["near"].id, purchase_order_id=po.id)
    sub = po.total_value
    assert "GST @ 5% (est.)" in doc.content
    assert f"Total (est.):       {sub * Decimal("1.05"):,.2f}" in doc.content
    assert "18%" not in doc.content


@pytest.mark.usefixtures("india")
def test_purchase_order_without_known_rate_shows_no_tax_figure(db, world):
    world["component"].hsn_code = "4819"
    db.commit()
    po = make_po(db, world["near"], world["component"], world["q_near"], status=POStatus.PLACED)
    doc = generate_document(db, DocumentType.PURCHASE_ORDER, world["near"].id, purchase_order_id=po.id)
    assert "GST @" not in doc.content
    assert "Total (excl. GST)" in doc.content
    assert "applicable rate for HSN 4819" in doc.content
