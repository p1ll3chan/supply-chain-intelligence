"""
Order Assistant backend behaviour: the agent still works when the AI provider is down, and
ordering drafts a real purchase-order email (not an agreement review) that waits for approval.
"""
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
