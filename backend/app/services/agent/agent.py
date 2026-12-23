"""
Procurement agent.

Two modes, same tools and the same audit trail (AgentRun.steps):
  llm       an LLM plans and calls tools in a loop (OpenAI tool calling), up to AGENT_MAX_STEPS
  playbook  deterministic workflows chosen from the goal's wording, used when no LLM is configured

The agent prepares work for people: it finds and ranks suppliers, drafts RFQs, paperwork and
messages, and analyses disruptions. Sending, signing and ordering stay with a human.
"""
import json
from abc import ABC, abstractmethod
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.models.procurement_document import AgentRun
from app.models.purchase_order import PurchaseOrder
from app.services.agent.tools import TOOL_SCHEMAS, call_tool

SYSTEM_PROMPT = """You are a procurement assistant for a manufacturing business in India.
You help the buyer find suppliers, request quotations, prepare agreements, and handle delivery problems.
Use the tools; never invent supplier names, prices, dates or ids. Ids in the context are authoritative.
Everything you create is a draft for a person to review: never claim something was sent or signed.
When writing to suppliers, be brief, polite and specific (quantities, dates, PO/RFQ numbers).
In anything a supplier reads, refer to orders by their PO number (e.g. PO-000123) and to items by
name, never by internal ids such as "Component ID 1" or "Purchase Order #3". Tool results give the
PO number, item name, quantity and need-by date to use.
Finish with a short summary of what you prepared and what the buyer should do next."""


class ToolCallingLLM(ABC):
    @abstractmethod
    def step(self, messages: List[Dict[str, Any]], tools: List[Dict[str, Any]]) -> Dict[str, Any]:
        """Return {"content": str|None, "tool_calls": [{"id", "name", "arguments": dict}]}"""


class LLMUnavailable(Exception):
    """The model could not be called at all (as opposed to a tool failing)."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


class OpenAIToolCallingLLM(ToolCallingLLM):
    """Tool calling over the OpenAI chat API, or any compatible one (e.g. OpenRouter)."""

    def __init__(self, client=None, model: Optional[str] = None):
        if client is None:
            settings = get_settings()
            import openai
            client, model = openai.OpenAI(api_key=settings.OPENAI_API_KEY), settings.OPENAI_MODEL
        self.client = client
        self.model = model

    def step(self, messages, tools):
        resp = self.client.chat.completions.create(
            model=self.model, messages=messages, temperature=0.2,
            # A step is a tool call or a short summary. Without a cap, providers reserve their
            # maximum output (e.g. 65k tokens) against the account balance on every request.
            max_tokens=2048,
            tools=[{"type": "function", "function": t} for t in tools],
        )
        from app.services.ai_client import record_tokens
        record_tokens(self, resp)
        msg = resp.choices[0].message
        calls = [{"id": c.id, "name": c.function.name, "arguments": json.loads(c.function.arguments or "{}")}
                 for c in (msg.tool_calls or [])]
        return {"content": msg.content, "tool_calls": calls}


def default_llm(prefs=None) -> Optional[ToolCallingLLM]:
    """OpenRouter's agent model if configured, else OpenAI, else None (built-in playbook).
    An organization that turned AI off gets the playbook; one that chose a model gets it."""
    from app.services.ai_client import openrouter_client
    if prefs is not None and not prefs.ai.enabled:
        return None
    routed = openrouter_client("agent", prefs.ai.agent_model if prefs is not None else None)
    if routed:
        return OpenAIToolCallingLLM(*routed)
    return OpenAIToolCallingLLM() if get_settings().OPENAI_API_KEY else None


class ProcurementAgent:
    def __init__(self, db: Session, llm: Optional[ToolCallingLLM] = None, max_steps: Optional[int] = None,
                 permissions: Optional[frozenset] = None):
        self.db = db
        self.permissions = permissions   # the starting member's permissions; None = internal use
        self.llm = llm
        self.max_steps = max_steps or get_settings().AGENT_MAX_STEPS

    # ---- public ---------------------------------------------------------
    def run(self, goal: str, context: Optional[Dict[str, Any]] = None) -> AgentRun:
        context = {k: v for k, v in (context or {}).items() if v is not None}
        run = AgentRun(goal=goal, mode="llm" if self.llm else "playbook", status="running",
                       context=context, steps=[])
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)
        try:
            if self.llm:
                try:
                    summary = self._run_llm(run, goal, context)
                except LLMUnavailable as e:
                    if run.steps:
                        raise  # it already acted; re-running a playbook could repeat those actions
                    # The model could not be reached (no credits, rate limit, outage): do the job with the
                    # built-in playbook instead of failing, and say so in the run
                    run.mode = "playbook"
                    run.steps = [{"tool": "fallback", "arguments": {}, "ok": True,
                                  "result": {"note": f"AI model unavailable ({e.reason}); used the built-in playbook."}}]
                    self.db.commit()
                    summary = self._run_playbook(run, goal, context)
            else:
                summary = self._run_playbook(run, goal, context)
            run.status, run.summary = "completed", summary
        except Exception as exc:
            self.db.rollback()
            run.status, run.summary = "failed", f"Stopped: {exc}"
        run.finished_at = datetime.now(timezone.utc)
        self.db.commit()
        self.db.refresh(run)
        return run

    # ---- shared ---------------------------------------------------------
    def _tool(self, run: AgentRun, name: str, args: Dict[str, Any]) -> Dict[str, Any]:
        try:
            result = call_tool(self.db, name, args, run_id=run.id, permissions=self.permissions)
            ok = True
        except Exception as exc:
            self.db.rollback()
            result, ok = {"error": str(exc)}, False
        run.steps = list(run.steps or []) + [{"tool": name, "arguments": args, "ok": ok,
                                               "result": json.loads(json.dumps(result, default=str))}]
        self.db.commit()
        return result

    # ---- LLM mode -------------------------------------------------------
    def _run_llm(self, run: AgentRun, goal: str, context: Dict[str, Any]) -> str:
        messages: List[Dict[str, Any]] = [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": f"Goal: {goal}\nContext (ids): {json.dumps(context)}"},
        ]
        for _ in range(self.max_steps):
            try:
                out = self.llm.step(messages, TOOL_SCHEMAS)
            except Exception as e:
                from app.services.rag import _describe_failure
                raise LLMUnavailable(_describe_failure(e)) from e
            if not out["tool_calls"]:
                return out["content"] or "Done."
            messages.append({"role": "assistant", "content": out["content"], "tool_calls": [
                {"id": c["id"], "type": "function",
                 "function": {"name": c["name"], "arguments": json.dumps(c["arguments"])}} for c in out["tool_calls"]]})
            for call in out["tool_calls"]:
                result = self._tool(run, call["name"], call["arguments"])
                messages.append({"role": "tool", "tool_call_id": call["id"],
                                 "content": json.dumps(result, default=str)[:8000]})
        return f"Reached the {self.max_steps}-step limit; review the steps taken so far."

    # ---- playbook mode --------------------------------------------------
    def _run_playbook(self, run: AgentRun, goal: str, ctx: Dict[str, Any]) -> str:
        g = goal.lower()
        if any(w in g for w in ("delay", "late", "disrupt", "stuck", "problem", "where is", "track")):
            return self._play_disruption(run, ctx)
        if any(w in g for w in ("agreement", "contract", "nda", "paperwork", "purchase order document")):
            return self._play_paperwork(run, ctx, g)
        if any(w in g for w in ("rfq", "quote", "quotation")):
            return self._play_sourcing(run, ctx, send_rfqs=True)
        if any(w in g for w in ("supplier", "source", "vendor", "find", "recommend")):
            return self._play_sourcing(run, ctx, send_rfqs=False)
        raise ValueError("Could not tell what to do. Mention suppliers, RFQs, an agreement/NDA, or a delivery problem, "
                         "or configure an LLM for free-form goals.")

    def _need(self, ctx, *keys):
        missing = [k for k in keys if k not in ctx]
        if missing:
            raise ValueError(f"Context needs: {', '.join(missing)}")

    def _play_sourcing(self, run, ctx, send_rfqs: bool) -> str:
        self._need(ctx, "component_id")
        found = self._tool(run, "discover_suppliers", {"component_id": ctx["component_id"],
                                                       **({"state": ctx["state"]} if "state" in ctx else {})})
        rec = self._tool(run, "recommend_suppliers", {"component_id": ctx["component_id"],
                                                      "buyer_profile_id": ctx.get("buyer_profile_id"),
                                                      "top_n": int(ctx.get("top_n", 5))})
        recs = rec.get("recommendations", [])
        if not recs:
            return f"Found {found.get('suppliers_found', 0)} suppliers but none met your constraints."
        lines = [f"Found {found.get('suppliers_found', 0)} suppliers; top matches for your priorities:"]
        lines += [f"{r['rank']}. {r['supplier_name']} ({r['final_score']:.0f}/100): {r['explanation']}" for r in recs[:3]]
        if send_rfqs:
            n = int(ctx.get("rfq_count", 3))
            ids = [r["supplier_id"] for r in recs[:n]]
            out = self._tool(run, "create_rfqs", {"component_id": ctx["component_id"], "supplier_ids": ids,
                                                  "buyer_profile_id": ctx.get("buyer_profile_id"),
                                                  **({"quantity": ctx["quantity"]} if "quantity" in ctx else {})})
            lines.append(f"Drafted {len(out.get('rfqs', []))} RFQ letters and emails. "
                         "Review and approve them in the Messages queue to send.")
        else:
            lines.append("Next: ask me to send RFQs to the top suppliers.")
        return "\n".join(lines)

    def _play_paperwork(self, run, ctx, g) -> str:
        self._need(ctx, "supplier_id")
        wanted = []
        if "nda" in g:
            wanted.append("NDA")
        if "agreement" in g or "contract" in g or "paperwork" in g:
            wanted.append("SUPPLY_AGREEMENT")
        if ("purchase order" in g or "paperwork" in g) and "purchase_order_id" in ctx:
            wanted.append("PURCHASE_ORDER")
        if "paperwork" in g and "NDA" not in wanted:
            wanted.insert(0, "NDA")
        docs = []
        for doc_type in wanted:
            out = self._tool(run, "draft_document", {
                "doc_type": doc_type, "supplier_id": ctx["supplier_id"],
                **{k: ctx[k] for k in ("component_id", "purchase_order_id", "buyer_profile_id", "terms") if k in ctx}})
            if "document_id" in out:
                docs.append(out)
        if not docs:
            raise ValueError("No documents could be drafted; check the ids in the context.")
        ids = ", ".join(f"{d['title']} (#{d['document_id']})" for d in docs)
        po = self.db.get(PurchaseOrder, ctx["purchase_order_id"]) if "purchase_order_id" in ctx else None
        if po is not None and [d["doc_type"] for d in docs] == ["PURCHASE_ORDER"]:
            # Only the purchase order: an order email, not an agreement review
            component = po.component
            subject = f"Purchase order {po.po_number}"
            body = (f"Dear Sir/Madam,\n\nPlease find attached purchase order {po.po_number} for "
                    f"{po.quantity:g} {component.unit if component else 'units'} of "
                    f"{component.component_name if component else 'the quoted item'}, as per your quotation.\n\n"
                    f"Required at our site by {po.required_inventory_date:%d %b %Y}.\n"
                    "Kindly confirm acceptance and your dispatch date by return email.\n\n"
                    "Regards,\nProcurement Team")
            next_step = "Review the order, then approve the email to send it to the supplier."
        else:
            subject = "Agreement documents for your review"
            body = ("Dear Sir/Madam,\n\nPlease find attached the following documents for your review: "
                    + ", ".join(d["title"] for d in docs)
                    + ".\nKindly share comments or a signed copy within 5 working days.\n\nRegards,\nProcurement Team")
            next_step = "Have legal review them, then approve the email to send."
        self._tool(run, "draft_message", {
            "supplier_id": ctx["supplier_id"], "subject": subject, "body": body,
            "document_id": docs[0]["document_id"], **({"purchase_order_id": ctx["purchase_order_id"]}
                                                       if "purchase_order_id" in ctx else {})})
        return f"Drafted {ids} and a cover email. {next_step}"

    def _play_disruption(self, run, ctx) -> str:
        self._need(ctx, "purchase_order_id")
        po_id = ctx["purchase_order_id"]
        self._tool(run, "get_tracking", {"purchase_order_id": po_id})
        assessment = self._tool(run, "assess_disruption", {"purchase_order_id": po_id})
        if "error" in assessment:
            raise ValueError(assessment["error"])
        sev = assessment["severity"]
        if sev == "none":
            return (f"{assessment['po_number']} is on track (expected {assessment['expected_arrival'][:10]}, "
                    f"based on {assessment['expected_arrival_basis'].replace('_', ' ')}). No action needed.")
        po = self.db.get(PurchaseOrder, po_id)
        best = next((o for o in assessment["options"] if o["recommended"]), None)
        self._tool(run, "draft_message", {
            "supplier_id": po.supplier_id, "purchase_order_id": po_id,
            "subject": f"Urgent: delivery status of PO {po.po_number}",
            "body": (f"Dear Sir/Madam,\n\nOur tracking shows PO {po.po_number} is expected around "
                     f"{assessment['expected_arrival'][:10]}, {assessment['expected_delay_days']:.0f} day(s) after the "
                     f"required date of {assessment['required_inventory_date'][:10]}.\n"
                     "Please confirm within 24 hours:\n  1. a firm dispatch/arrival date\n"
                     "  2. whether ready quantities can be dispatched now as a partial shipment\n"
                     "  3. your recovery plan\n\nAs per our agreement, late-delivery terms may apply.\n\n"
                     "Regards,\nProcurement Team")})
        lines = [f"Severity: {sev}. Expected delay {assessment['expected_delay_days']:.1f} days "
                 f"({assessment['expected_arrival_basis'].replace('_', ' ')})."]
        if assessment.get("stock_position") and assessment["stock_position"]["units_short"] > 0:
            lines.append(f"Stock runs short by ~{assessment['stock_position']['units_short']:.0f} units.")
        if best:
            lines.append(f"Recommended: {best['title']} (recovers ~{best['recovers_days']} days, "
                         f"extra cost ~{best['estimated_extra_cost']:,.0f}).")
        lines.append("An escalation email to the supplier is drafted for your approval.")
        return " ".join(lines)
