"""
End-to-end check of the definition of done, with two organizations, against a running stack.

Everything goes through the public web address (nginx -> API), as a browser would. Emails are
read from Mailpit (deploy/e2e/compose.e2e.yml). Plan changes use the staff script inside the
API container. Creates throwaway accounts and workspaces: run it on a test stack only.

    python deploy/e2e/two_orgs.py --base http://127.0.0.1:18080 --mail http://127.0.0.1:18025 \
        --exec "docker compose -p sci-e2e -f deploy/compose.prod.yml -f deploy/e2e/compose.e2e.yml --env-file ENV exec -T api"

Needs httpx and openpyxl (both in backend/requirements.lock). Exit code 1 if any check fails.
"""
from __future__ import annotations

import argparse
import io
import re
import secrets
import shlex
import subprocess
import sys
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Callable, Dict, List, Optional

import httpx
from openpyxl import Workbook

RUN = secrets.token_hex(3)
LIMITED: List[str] = []         # auth calls that hit the per-IP rate limit
RESULTS: List[tuple] = []          # (definition-of-done item, check, ok, detail)


def check(item: str, what: str, ok: bool, detail: str = "") -> bool:
    RESULTS.append((item, what, bool(ok), detail))
    print(f"  {'ok  ' if ok else 'FAIL'} [{item}] {what}{'' if ok or not detail else ' -- ' + detail}")
    return bool(ok)


def gap(item: str, what: str) -> None:
    RESULTS.append((item, what, None, ""))
    print(f"  GAP  [{item}] {what}")


# --- mail -----------------------------------------------------------------------------------------

class Mail:
    def __init__(self, base: str):
        self.http = httpx.Client(base_url=base, timeout=10)

    def link_token(self, to: str, kind: str, timeout: float = 60) -> str:
        """Token from the newest email to `to` containing a #<kind>?token=... link."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            msgs = self.http.get("/api/v1/messages", params={"limit": 200}).json().get("messages", [])
            for m in msgs:                                   # newest first
                if any(a.get("Address", "").lower() == to.lower() for a in m.get("To", [])):
                    text = self.http.get(f"/api/v1/message/{m['ID']}").json().get("Text", "")
                    found = re.search(rf"#{kind}\?token=([\w-]+)", text)
                    if found:
                        return found.group(1)
            time.sleep(1)
        raise AssertionError(f"no {kind} email to {to} within {timeout:.0f}s")


# --- API client -----------------------------------------------------------------------------------

@dataclass
class User:
    name: str
    email: str
    password: str = field(default_factory=lambda: "E2e-" + secrets.token_hex(10))
    http: httpx.Client = None

    def __post_init__(self):
        self.http = httpx.Client(base_url=ARGS.base + "/api/v1", timeout=120)

    def req(self, method: str, path: str, **kw) -> httpx.Response:
        r = self.http.request(method, path, **kw)
        # All test users share one IP: the per-IP sign-in limit (20/min) applies. Wait it out.
        for _ in range(6):
            if r.status_code != 429 or not path.startswith(("/auth/", "/invitations")):
                break
            LIMITED.append(path)
            time.sleep(12)
            r = self.http.request(method, path, **kw)
        # The session cookie is Secure, which httpx won't send over plain http; use the same
        # session as a Bearer token (an API client's way of signing in, no CSRF token needed)
        m = re.search(r"sci_session=([^;]+)", r.headers.get("set-cookie", ""))
        if m:
            self.http.headers["Authorization"] = f"Bearer {m.group(1)}"
        return r

    def get(self, path, **kw): return self.req("GET", path, **kw)
    def post(self, path, **kw): return self.req("POST", path, **kw)
    def put(self, path, **kw): return self.req("PUT", path, **kw)
    def patch(self, path, **kw): return self.req("PATCH", path, **kw)

    def use(self, org_id: int) -> None:
        r = self.post("/auth/active-organization", json={"organization_id": org_id})
        assert r.status_code == 200, r.text


def bom(name: str) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(["component_name", "component_category", "quantity_required", "unit", "required_date"])
    ws.append([name, "Raw material", 5000, "pcs", (date.today() + timedelta(days=60)).isoformat()])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def staff(*args: str) -> str:
    out = subprocess.run([*shlex.split(ARGS.exec), *args], capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        raise AssertionError(f"{' '.join(args)} failed: {out.stderr.strip() or out.stdout.strip()}")
    return out.stdout


# --- the walk-through ------------------------------------------------------------------------------

def main() -> int:
    mail = Mail(ARGS.mail)
    alice = User("Alice (owner, org A)", f"alice-{RUN}@a.e2e.test")
    bob = User("Bob (owner, org B)", f"bob-{RUN}@b.e2e.test")
    carol = User("Carol (member of both)", f"carol-{RUN}@shared.e2e.test")
    dave = User("Dave (viewer, org A)", f"dave-{RUN}@a.e2e.test")
    people = [alice, bob, carol, dave]

    print("\nAccounts")
    for u in people:
        r = u.post("/auth/register", json={"email": u.email, "password": u.password, "full_name": u.name})
        check("register", f"{u.name} registers", r.status_code == 202, r.text)
        token = mail.link_token(u.email, "verify-email")
        r = u.post("/auth/verify-email", json={"token": token})
        check("register", f"{u.name} verifies the emailed link", r.status_code == 200, r.text)
        r = u.post("/auth/login", json={"email": u.email, "password": u.password})
        check("register", f"{u.name} signs in", r.status_code == 200, r.text)

    print("\nOrganizations")
    r = alice.post("/organizations", json={"name": f"Asha Textiles {RUN}", "country": "IN",
                                           "default_currency": "INR", "timezone": "Asia/Kolkata",
                                           "tax_jurisdiction": "IN-TN"})
    check("create organization", "Alice creates org A (India, INR)", r.status_code == 201, r.text)
    org_a = r.json()
    r = bob.post("/organizations", json={"name": f"Berg Bremsen {RUN}", "country": "DE",
                                         "default_currency": "EUR", "timezone": "Europe/Berlin"})
    check("create organization", "Bob creates org B (Germany, EUR)", r.status_code == 201, r.text)
    org_b = r.json()
    check("create organization", "new organizations start on the starter plan",
          org_a.get("plan") == org_b.get("plan") == "starter", f"{org_a.get('plan')}, {org_b.get('plan')}")
    staff("python", "scripts/set_plan.py", org_a["slug"], "professional")
    check("create organization", "staff moves org A to professional",
          alice.get("/billing").json()["plan"]["code"] == "professional")

    print("\nInvitations and membership")
    for owner, who, role in ((alice, carol, "PROCUREMENT_OFFICER"), (alice, dave, "VIEWER"),
                             (bob, carol, "INVENTORY_MANAGER")):
        r = owner.post("/organizations/current/invitations", json={"email": who.email, "role": role})
        check("invite", f"{owner.name.split()[0]} invites {who.name.split()[0]} as {role}", r.status_code == 201, r.text)
    # Carol has two invitations; accept each from its own email
    deadline = time.time() + 60
    accepted = set()
    while len(accepted) < 2 and time.time() < deadline:
        msgs = mail.http.get("/api/v1/messages", params={"limit": 200}).json()["messages"]
        for m in msgs:
            if any(a["Address"] == carol.email for a in m["To"]) and m["ID"] not in accepted:
                text = mail.http.get(f"/api/v1/message/{m['ID']}").json()["Text"]
                t = re.search(r"#accept-invitation\?token=([\w-]+)", text)
                if t:
                    r = carol.post("/invitations/accept", json={"token": t.group(1)})
                    check("invite", "Carol accepts an emailed invitation", r.status_code == 200, r.text)
                    accepted.add(m["ID"])
        time.sleep(1)
    r = dave.post("/invitations/accept", json={"token": mail.link_token(dave.email, "accept-invitation")})
    check("invite", "Dave accepts his invitation", r.status_code == 200, r.text)
    roles = {m["organization_id"]: m["role"] for m in carol.get("/auth/me").json().get("memberships", [])}
    check("multiple organizations", "Carol belongs to both, with a different role in each",
          roles.get(org_a["id"]) == "PROCUREMENT_OFFICER" and roles.get(org_b["id"]) == "INVENTORY_MANAGER", str(roles))
    carol.use(org_b["id"])
    check("multiple organizations", "Carol switches to org B",
          carol.get("/organizations/current").json()["id"] == org_b["id"])
    carol.use(org_a["id"])

    print("\nBOM and suppliers")
    r = alice.post("/components/import", files={"file": ("bom.xlsx", bom(f"Cotton Fabric {RUN}"), "application/vnd.ms-excel")})
    check("BOM isolation", "Alice imports a BOM into org A", r.status_code == 201, r.text)
    comp_a = r.json()[0]
    r = bob.post("/components/import", files={"file": ("bom.xlsx", bom(f"Brake Pad {RUN}"), "application/vnd.ms-excel")})
    check("BOM isolation", "Bob imports a BOM into org B", r.status_code == 201, r.text)
    comp_b = r.json()[0]
    names_b = [c["component_name"] for c in bob.get("/components").json()]
    check("BOM isolation", "org B's component list has none of org A's", comp_a["component_name"] not in names_b, str(names_b))
    check("BOM isolation", "Bob can't open org A's component by id", bob.get(f"/components/{comp_a['id']}").status_code == 404)
    r = alice.post(f"/components/{comp_a['id']}/discover-suppliers")
    check("BOM isolation", "supplier discovery in org A", r.status_code == 201 and r.json(), r.text)
    sup_a = r.json()[0]["supplier_id"]
    r = bob.post(f"/components/{comp_b['id']}/discover-suppliers")
    check("BOM isolation", "supplier discovery in org B", r.status_code == 201 and r.json(), r.text)
    sup_b = r.json()[0]["supplier_id"]
    check("BOM isolation", "Bob can't open org A's supplier", bob.get(f"/sourcing/suppliers/{sup_a}").status_code == 404)
    check("BOM isolation", "Bob can't list org A's component suppliers",
          bob.get(f"/components/{comp_a['id']}/suppliers").status_code == 404)
    ids_b = {s["id"] for s in bob.get("/sourcing/suppliers").json()}
    check("BOM isolation", "org B's supplier list has none of org A's", sup_a not in ids_b, str(ids_b))

    print("\nRoles")
    r = dave.post("/components/import", files={"file": ("bom.xlsx", bom("Viewer try"), "application/vnd.ms-excel")})
    check("roles", "a viewer can't import a BOM", r.status_code == 403, str(r.status_code))
    check("roles", "a viewer can read components", dave.get("/components").status_code == 200)
    r = dave.post("/organizations/current/invitations", json={"email": f"x-{RUN}@e2e.test", "role": "VIEWER"})
    check("roles", "a viewer can't invite", r.status_code == 403, str(r.status_code))

    print("\nRFQ, quotation, scoring and ranking (org A)")
    r = carol.post("/rfqs", json={"component_id": comp_a["id"], "supplier_id": sup_a, "quantity_requested": 5000})
    check("supplier ranking", "procurement officer creates an RFQ", r.status_code == 201, r.text)
    rfq = r.json()
    check("supplier ranking", "RFQ sent", carol.post(f"/rfqs/{rfq['id']}/send").json().get("status") == "SENT")
    r = carol.post(f"/rfqs/{rfq['id']}/response", json={
        "price": "138.40", "lead_time_days": 21, "quality_score": 8.4, "moq": 1000,
        "financial_stability_score": 7.9, "sustainability_score": 7.0, "payment_terms": "Net 45",
        "capacity_flexibility_score": 7.5})
    check("supplier ranking", "quotation recorded in the workspace currency",
          r.status_code == 201 and r.json().get("currency") == "INR", r.text)
    quote = r.json()
    r = alice.post(f"/components/{comp_a['id']}/score-suppliers", json={})
    check("supplier ranking", "scoring with the workspace's default weights", r.status_code == 201 and r.json(), r.text)
    ranking = alice.get(f"/components/{comp_a['id']}/supplier-ranking").json()
    check("supplier ranking", "ranking lists the quoted supplier first", ranking and ranking[0]["supplier_id"] == sup_a, str(ranking)[:200])
    r = bob.get(f"/components/{comp_a['id']}/supplier-ranking")
    check("supplier ranking", "Bob can't see org A's ranking", r.status_code == 404, f"{r.status_code} {r.text[:150]}")
    r = alice.get(f"/components/{comp_a['id']}/recommendations")
    check("ROQ / recommendations", "buyer-aware supplier recommendations", r.status_code == 200, r.text[:200])

    print("\nPurchase order (org A)")
    required = (date.today() + timedelta(days=45)).isoformat() + "T00:00:00Z"
    promised = (date.today() + timedelta(days=30)).isoformat() + "T00:00:00Z"
    r = carol.post("/purchase-orders", json={"component_id": comp_a["id"], "supplier_id": sup_a,
                                            "quotation_id": quote["id"], "quantity": 5000, "unit_price": "138.40",
                                            "required_inventory_date": required, "promised_delivery_date": promised})
    check("purchase orders", "officer creates a draft PO", r.status_code == 201, r.text)
    po = r.json()
    check("purchase orders", "total is exact and in INR", po.get("total_value") == 692000 and po.get("currency") == "INR",
          f"{po.get('total_value')} {po.get('currency')}")
    r = carol.patch(f"/purchase-orders/{po['id']}/status", json={"status": "APPROVED"})
    check("roles", "a procurement officer can't approve a PO", r.status_code == 403, str(r.status_code))
    r = alice.patch(f"/purchase-orders/{po['id']}/status", json={"status": "APPROVED"})
    check("purchase orders", "owner approves", r.status_code == 200, r.text)
    r = alice.patch(f"/purchase-orders/{po['id']}/status", json={"status": "PLACED"})
    check("purchase orders", "owner places the order", r.status_code == 200, r.text)
    check("purchase orders", "Bob can't open org A's PO", bob.get(f"/purchase-orders/{po['id']}").status_code == 404)
    check("purchase orders", "org B's PO list is empty", bob.get("/purchase-orders").json() == [])

    print("\nProcurement assistant (org A professional, org B starter)")
    r = alice.post("/agent/runs", json={"goal": "Prepare the purchase order document and email it to the supplier",
                                        "context": {"supplier_id": sup_a, "component_id": comp_a["id"],
                                                    "purchase_order_id": po["id"]}})
    check("procurement assistant", "assistant drafts the PO document and supplier email", r.status_code == 201, r.text[:300])
    msgs = alice.get(f"/messages?purchase_order_id={po['id']}").json()
    check("procurement assistant", "a draft email waits for approval", bool(msgs) and msgs[0]["status"] != "SENT", str(msgs)[:200])
    if msgs:
        m = msgs[0]
        check("procurement assistant", "unapproved email can't be sent", alice.post(f"/messages/{m['id']}/send").status_code == 400)
        alice.post(f"/messages/{m['id']}/approve", json={})
        r = alice.post(f"/messages/{m['id']}/send")
        check("procurement assistant", "approved email is sent (recorded; supplier email is log-only)",
              r.status_code == 200 and r.json().get("status") == "SENT", r.text[:200])
        r = bob.get(f"/messages?purchase_order_id={po['id']}")
        check("documents isolation", "Bob can't read org A's supplier messages",
              r.status_code == 404 or (r.status_code == 200 and r.json() == []), f"{r.status_code} {r.text[:150]}")
        doc_id = m.get("document_id")
        if doc_id:
            check("documents isolation", "Bob can't open org A's PO document", bob.get(f"/paperwork/{doc_id}").status_code == 404)
    r = bob.post("/agent/runs", json={"goal": "Find suppliers for brake pads", "context": {"component_id": comp_b["id"]}})
    check("procurement assistant", "starter plan gets a clear upgrade answer (402)", r.status_code == 402, r.text[:200])

    print("\nDelivery tracking (org A)")
    r = alice.post(f"/purchase-orders/{po['id']}/shipment", json={
        "origin_name": "Tiruppur mill", "origin_latitude": 11.1085, "origin_longitude": 77.3411,
        "destination_name": "Chennai plant", "destination_latitude": 13.0827, "destination_longitude": 80.2707,
        "vehicle_number": "TN39AB1234"})
    check("delivery tracking", "shipment created", r.status_code == 201, r.text[:200])
    if r.status_code == 201:
        sid = r.json()["shipment_id"] if "shipment_id" in r.json() else r.json().get("id")
        r = alice.post(f"/shipments/{sid}/pings", json={"latitude": 11.9, "longitude": 78.9})
        check("delivery tracking", "location ping recorded", r.status_code in (200, 201), r.text[:200])
        t = alice.get(f"/purchase-orders/{po['id']}/tracking").json()
        check("delivery tracking", "tracking shows progress and ETA", (t.get("progress_pct") or 0) > 0 and t.get("eta"), str(t)[:200])
        check("delivery tracking", "Bob can't post pings to org A's shipment",
              bob.post(f"/shipments/{sid}/pings", json={"latitude": 12, "longitude": 79}).status_code == 404)

    print("\nArrival and inventory predictions (org A)")
    r = alice.get(f"/ml/purchase-orders/{po['id']}/prediction")
    check("predictions", "arrival prediction", r.status_code == 200 and "delay_probability" in r.json(), r.text[:200])
    check("predictions", "Bob can't get org A's prediction", bob.get(f"/ml/purchase-orders/{po['id']}/prediction").status_code == 404)
    r = carol.put(f"/components/{comp_a['id']}/inventory", json={"current_stock": 3000})
    check("roles", "a procurement officer can't change stock levels", r.status_code == 403, str(r.status_code))
    r = alice.put(f"/components/{comp_a['id']}/inventory", json={"current_stock": 3000, "reserved_stock": 500,
                                                                  "safety_stock": 800, "daily_consumption": 120})
    check("predictions", "stock levels recorded", r.status_code == 200, r.text[:200])
    r = alice.get(f"/purchase-orders/{po['id']}/inventory-risk")
    check("predictions", "inventory risk with stock-out forecast",
          r.status_code == 200 and "days_until_stockout" in r.json(), r.text[:200])
    carol.use(org_b["id"])
    r = carol.put(f"/components/{comp_b['id']}/inventory", json={"current_stock": 40})
    check("roles", "the same person is inventory manager in org B and can set stock there", r.status_code == 200, r.text[:200])
    check("roles", "...but can't touch org A's components from org B",
          carol.put(f"/components/{comp_a['id']}/inventory", json={"current_stock": 1}).status_code == 404)
    carol.use(org_a["id"])
    gap("ROQ / recommendations", "No reorder-quantity (ROQ) feature exists in the product; nothing to verify")

    print("\nSupplier documents (RAG)")
    secret = f"Defect rate 0.3% audited by Asha QA {RUN}"
    r = alice.post("/suppliers/documents", json={"supplier_id": sup_a, "title": "Quality audit",
                                                 "source_type": "pdf", "content": secret})
    check("documents isolation", "org A uploads a supplier document", r.status_code == 201, r.text[:200])
    r = alice.post(f"/suppliers/{sup_a}/search", json={"query": "defect rate audit", "top_k": 3})
    check("documents isolation", "org A finds it by search", r.status_code == 200 and r.json().get("total", 0) >= 1, r.text[:200])
    check("documents isolation", "Bob can't list org A's supplier documents",
          bob.get(f"/suppliers/{sup_a}/documents").status_code == 404)
    check("documents isolation", "Bob can't search org A's supplier",
          bob.post(f"/suppliers/{sup_a}/search", json={"query": "defect rate", "top_k": 3}).status_code == 404)
    r = bob.post(f"/suppliers/{sup_b}/search", json={"query": secret, "top_k": 5})
    check("documents isolation", "Bob's own search never returns org A's text", secret not in r.text, r.text[:200])

    print("\nBackground jobs and notifications")
    def notes(u):
        return [n.get("title", "") + " " + (n.get("body") or "") for n in u.get("/notifications").json().get("items", [])]
    deadline = time.time() + 30
    while time.time() < deadline and not any("Carol" in n or carol.email in n for n in notes(alice)):
        time.sleep(1)
    a_notes, b_notes = notes(alice), notes(bob)
    check("background jobs", "org A's owner is notified that Carol joined", any("Carol" in n or carol.email in n for n in a_notes), str(a_notes)[:200])
    check("background jobs", "org B's owner gets nothing from org A",
          not any(org_a["name"] in n or comp_a["component_name"] in n or po["po_number"] in n for n in b_notes), str(b_notes)[:200])
    # "PO needs approval" emails are sent by the worker from a queued job that carries its
    # organization; the subject is built inside that organization's scope
    subject = f"[{org_a['name']}] {po['po_number']} needs approval"
    deadline, got = time.time() + 60, []
    while time.time() < deadline and not got:
        got = [m for m in mail.http.get("/api/v1/messages", params={"limit": 200}).json()["messages"]
               if m["Subject"] == subject]
        time.sleep(1)
    recipients = {a["Address"] for m in got for a in m["To"]}
    check("background jobs", "worker job emails org A's approver, built in org A's scope",
          alice.email in recipients, subject)
    check("background jobs", "nobody in org B gets org A's job email",
          not recipients & {bob.email}, str(recipients))

    print("\nMoney, settings and audit isolation")
    r = bob.post("/exchange-rates", json={"base_currency": "USD", "quote_currency": "EUR", "rate": "0.92",
                                          "effective_date": date.today().isoformat()})
    check("two organizations", "org B records an exchange rate", r.status_code == 201, r.text[:200])
    check("two organizations", "org A doesn't see org B's rates",
          all(x["quote_currency"] != "EUR" for x in alice.get("/exchange-rates").json()))
    audit_b = bob.get("/organizations/current/audit-log").json()
    check("two organizations", "org B's audit log has no org A events",
          not any(str(po["id"]) == str(e.get("entity_id")) and e.get("entity_type") == "purchase_order" for e in audit_b)
          and not any(carol.email in str(e.get("details")) and "PROCUREMENT_OFFICER" in str(e.get("details")) for e in audit_b))
    r = bob.patch("/organizations/current", json={"name": "Hijack"}, headers={"X-Organization-Id": str(org_a["id"])})
    check("two organizations", "a forged organization header is ignored: org A unchanged",
          alice.get("/organizations/current").json()["name"] == org_a["name"])
    check("two organizations", "...and the change applied to Bob's own signed-in org",
          r.status_code == 200 and bob.get("/organizations/current").json()["name"] == "Hijack", r.text[:200])
    return 0


def report() -> int:
    failed = [r for r in RESULTS if r[2] is False]
    gaps = [r for r in RESULTS if r[2] is None]
    passed = [r for r in RESULTS if r[2] is True]
    print(f"\n{len(passed)} passed, {len(failed)} failed, {len(gaps)} gaps"
          f" (sign-in rate limit hit {len(LIMITED)} times and waited out)")
    by_item: Dict[str, List[Optional[bool]]] = {}
    for item, _, ok, _ in RESULTS:
        by_item.setdefault(item, []).append(ok)
    for item, oks in by_item.items():
        state = "FAIL" if False in oks else ("GAP " if None in oks else "ok  ")
        print(f"  {state} {item} ({sum(1 for o in oks if o)}/{len(oks)})")
    return 1 if failed else 0


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--base", default="http://127.0.0.1:18080")
    p.add_argument("--mail", default="http://127.0.0.1:18025")
    p.add_argument("--exec", required=True, help="command prefix that runs a command in the API container")
    ARGS = p.parse_args()
    try:
        main()
    except Exception as e:                      # a crash is a failure of whatever was being checked
        check("run", "walk-through completed", False, f"{type(e).__name__}: {e}")
    sys.exit(report())
