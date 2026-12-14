"""
Fleetbase integration: outbound delivery orders, signed inbound webhooks, manual sync.
Fleetbase itself is replaced by an httpx.MockTransport, so requests are checked byte for byte.
"""
import json
import time

import httpx
import pytest

import app.api.routes.fleetbase as fleetbase_routes
from app.core.config import get_settings
from app.integrations.fleetbase import FleetbaseClient, point_from, sign, verify_signature
from app.models.purchase_order import POStatus, PurchaseOrder
from app.models.shipment import IntegrationEventReceipt, LocationPing, Shipment, ShipmentStatus
from app.models.supply_chain_event import EventType, SupplyChainEvent
from tests.test_platform import BENGALURU, make_po, world  # noqa: F401  (world is a fixture)

SECRET = "whsec_test"
API_KEY = "flb_test_key"


@pytest.fixture()
def fleetbase_env(monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "FLEETBASE_API_URL", "http://fleetbase.test")
    monkeypatch.setattr(s, "FLEETBASE_API_KEY", API_KEY)
    monkeypatch.setattr(s, "FLEETBASE_WEBHOOK_SECRET", SECRET)
    return s


@pytest.fixture()
def fake_fleetbase(monkeypatch, fleetbase_env):
    """Route all Fleetbase calls to an in-memory handler. Returns (requests, responses)."""
    requests, responses = [], {}

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        key = (request.method, request.url.path)
        status, body = responses.get(key, (404, {"errors": ["not found"]}))
        return httpx.Response(status, json=body)

    def client():
        return FleetbaseClient("http://fleetbase.test", API_KEY, transport=httpx.MockTransport(handler))

    monkeypatch.setattr(fleetbase_routes.fleetbase, "get_client", client)
    return requests, responses


def placed_po_with_shipment(client, db, world, status=POStatus.PLACED):
    po = make_po(db, world["near"], world["component"], world["q_near"], status=status)
    r = client.post(f"/api/v1/purchase-orders/{po.id}/shipment", json={
        "destination_name": "Asha Garments, Peenya", "destination_latitude": BENGALURU[0],
        "destination_longitude": BENGALURU[1]})
    assert r.status_code == 201, r.text
    return po


def link_order(db, po, order_id="order_abc"):
    shipment = db.query(Shipment).filter_by(purchase_order_id=po.id).one()
    shipment.external_provider, shipment.external_order_id = "fleetbase", order_id
    db.commit()
    return shipment


def post_webhook(client, payload, secret=SECRET, timestamp=None):
    raw = json.dumps(payload).encode()
    headers = {"Content-Type": "application/json", "X-Fleetbase-Signature": sign(raw, secret, timestamp)}
    return client.post("/api/v1/integrations/fleetbase/webhook", content=raw, headers=headers)


def order_event(event, order_id="order_abc", event_id="evt_1", **order):
    return {"id": event_id, "api_version": "v1", "event": event, "created_at": "2026-12-14T09:00:00Z",
            "data": {"id": order_id, "status": event.split(".")[1], **order}}


# ---------------------------------------------------------------- signatures & parsing
class TestSignature:
    BODY = b'{"event":"order.completed"}'

    def test_valid_signature(self):
        assert verify_signature(self.BODY, sign(self.BODY, SECRET), SECRET)

    def test_tampered_body_wrong_secret_and_missing_header_fail(self):
        header = sign(self.BODY, SECRET)
        assert not verify_signature(self.BODY + b" ", header, SECRET)
        assert not verify_signature(self.BODY, header, "other-secret")
        assert not verify_signature(self.BODY, None, SECRET)
        assert not verify_signature(self.BODY, header, "")

    def test_old_signature_is_rejected(self):
        old = int(time.time()) - 301
        assert not verify_signature(self.BODY, sign(self.BODY, SECRET, old), SECRET)

    def test_any_matching_v1_is_accepted_during_secret_rotation(self):
        ts = int(time.time())
        good = sign(self.BODY, SECRET, ts).split("v1=")[1]
        assert verify_signature(self.BODY, f"t={ts},v1=deadbeef,v1={good}", SECRET)


class TestPointParsing:
    @pytest.mark.parametrize("value,expected", [
        ({"type": "Point", "coordinates": [77.59, 12.97]}, (12.97, 77.59)),
        ({"latitude": 12.97, "longitude": 77.59}, (12.97, 77.59)),
        ({"lat": "12.97", "lng": "77.59"}, (12.97, 77.59)),
        ([12.97, 77.59], (12.97, 77.59)),
        ({"type": "Point", "coordinates": [0, 0]}, None),   # Fleetbase's "no location"
        ({"latitude": 99, "longitude": 10}, None),
        (None, None),
    ])
    def test_shapes(self, value, expected):
        assert point_from(value) == expected


# ---------------------------------------------------------------- outbound
class TestCreateOrder:
    def test_sends_supplier_to_warehouse_order_and_links_it(self, client, db, world, fake_fleetbase):
        requests, responses = fake_fleetbase
        responses[("POST", "/v1/orders")] = (200, {
            "id": "order_abc", "status": "created", "tracking_number": {"tracking_number": "FLB-123"}})
        po = placed_po_with_shipment(client, db, world)

        r = client.post(f"/api/v1/purchase-orders/{po.id}/fleetbase-order")
        assert r.status_code == 201, r.text
        assert r.json()["fleetbase_order_id"] == "order_abc"

        sent = requests[0]
        assert sent.headers["Authorization"] == f"Bearer {API_KEY}"
        body = json.loads(sent.content)
        assert body["internal_id"] == po.po_number
        assert (body["pickup"]["latitude"], body["pickup"]["longitude"]) == (11.1085, 77.3411)   # supplier
        assert (body["dropoff"]["latitude"], body["dropoff"]["longitude"]) == BENGALURU          # warehouse
        assert body["dropoff"]["street1"] == "Asha Garments, Peenya"   # coordinates + street skip geocoding
        assert body["meta"]["purchase_order_id"] == po.id

        shipment = db.query(Shipment).filter_by(purchase_order_id=po.id).one()
        assert (shipment.external_order_id, shipment.carrier, shipment.tracking_number) == \
               ("order_abc", "Fleetbase", "FLB-123")

        again = client.post(f"/api/v1/purchase-orders/{po.id}/fleetbase-order")
        assert again.status_code == 400 and "Already sent" in again.json()["detail"]
        assert len(requests) == 1

    def test_needs_a_registered_shipment_and_a_placed_po(self, client, db, world, fake_fleetbase):
        po = make_po(db, world["near"], world["component"], world["q_near"], status=POStatus.PLACED)
        r = client.post(f"/api/v1/purchase-orders/{po.id}/fleetbase-order")
        assert r.status_code == 400 and "Register the shipment" in r.json()["detail"]

        draft = make_po(db, world["far"], world["component"], world["q_far"], status=POStatus.DRAFT)
        r = client.post(f"/api/v1/purchase-orders/{draft.id}/fleetbase-order")
        assert r.status_code == 400 and "DRAFT" in r.json()["detail"]
        assert fake_fleetbase[0] == []

    def test_fleetbase_validation_error_is_reported(self, client, db, world, fake_fleetbase):
        _, responses = fake_fleetbase
        responses[("POST", "/v1/orders")] = (422, {"errors": ["The pickup field is required."]})
        po = placed_po_with_shipment(client, db, world)
        r = client.post(f"/api/v1/purchase-orders/{po.id}/fleetbase-order")
        assert r.status_code == 502
        assert r.json()["detail"] == "Fleetbase: The pickup field is required."
        assert db.query(Shipment).filter_by(purchase_order_id=po.id).one().external_order_id is None

    def test_unconfigured_integration_returns_503(self, client, db, world, monkeypatch):
        monkeypatch.setattr(get_settings(), "FLEETBASE_API_URL", "")
        po = placed_po_with_shipment(client, db, world)
        r = client.post(f"/api/v1/purchase-orders/{po.id}/fleetbase-order")
        assert r.status_code == 503 and "not configured" in r.json()["detail"]


# ---------------------------------------------------------------- inbound webhooks
class TestWebhookSecurity:
    def test_refuses_when_no_secret_configured(self, client, monkeypatch):
        monkeypatch.setattr(get_settings(), "FLEETBASE_WEBHOOK_SECRET", "")
        assert post_webhook(client, order_event("order.completed")).status_code == 503

    def test_rejects_bad_or_stale_signature(self, client, fleetbase_env):
        assert post_webhook(client, order_event("order.completed"), secret="wrong").status_code == 401
        stale = int(time.time()) - 3600
        assert post_webhook(client, order_event("order.completed"), timestamp=stale).status_code == 401


class TestWebhookEffects:
    def test_dispatch_moves_po_in_progress_and_updates_prediction(self, client, db, world, fleetbase_env):
        po = placed_po_with_shipment(client, db, world)
        link_order(db, po)

        r = post_webhook(client, order_event("order.dispatched"))
        assert r.status_code == 200 and r.json()["status"] == "processed", r.text

        db.expire_all()
        assert db.get(PurchaseOrder, po.id).status == POStatus.IN_PROGRESS
        shipment = db.query(Shipment).filter_by(purchase_order_id=po.id).one()
        assert shipment.status == ShipmentStatus.IN_TRANSIT and shipment.external_status == "dispatched"
        events = db.query(SupplyChainEvent).filter_by(purchase_order_id=po.id).all()
        assert [e.event_type for e in events] == [EventType.SHIPMENT_DISPATCHED]
        assert client.get(f"/api/v1/purchase-orders/{po.id}/prediction-history").json()

    def test_driver_position_becomes_a_tracking_ping(self, client, db, world, fleetbase_env):
        po = placed_po_with_shipment(client, db, world)
        link_order(db, po)
        payload = order_event("order.started", driver_assigned={
            "id": "driver_1", "location": {"type": "Point", "coordinates": [77.45, 11.6]}})

        assert post_webhook(client, payload).json()["outcome"].startswith("ping")
        ping = db.query(LocationPing).one()
        assert (ping.latitude, ping.longitude, ping.source) == (11.6, 77.45, "fleetbase")
        tracking = client.get(f"/api/v1/purchase-orders/{po.id}/tracking").json()
        assert tracking["current_position"]["latitude"] == 11.6 and tracking["progress_pct"] > 0

    def test_retried_delivery_is_applied_once(self, client, db, world, fleetbase_env):
        po = placed_po_with_shipment(client, db, world)
        link_order(db, po)
        assert post_webhook(client, order_event("order.dispatched")).json()["status"] == "processed"
        assert post_webhook(client, order_event("order.dispatched")).json()["status"] == "duplicate"
        assert db.query(SupplyChainEvent).filter_by(purchase_order_id=po.id).count() == 1
        assert db.query(IntegrationEventReceipt).count() == 1

    def test_completion_delivers_po_even_without_dispatch_event(self, client, db, world, fleetbase_env):
        po = placed_po_with_shipment(client, db, world)
        link_order(db, po)
        assert post_webhook(client, order_event("order.completed")).json()["outcome"] == "delivered"
        db.expire_all()
        assert db.get(PurchaseOrder, po.id).status == POStatus.DELIVERED   # PLACED -> IN_PROGRESS -> DELIVERED
        shipment = db.query(Shipment).filter_by(purchase_order_id=po.id).one()
        assert shipment.status == ShipmentStatus.ARRIVED and shipment.arrived_at is not None

    def test_failed_delivery_raises_transit_delay(self, client, db, world, fleetbase_env):
        po = placed_po_with_shipment(client, db, world, status=POStatus.IN_PROGRESS)
        link_order(db, po)
        post_webhook(client, order_event("order.failed"))
        event = db.query(SupplyChainEvent).filter_by(purchase_order_id=po.id).one()
        assert event.event_type == EventType.TRANSIT_DELAY and event.payload["delay_days"] == 1

    def test_cancel_changes_nothing_but_is_recorded(self, client, db, world, fleetbase_env):
        po = placed_po_with_shipment(client, db, world)
        link_order(db, po)
        r = post_webhook(client, order_event("order.canceled")).json()
        assert r["outcome"] == "canceled_needs_attention"
        db.expire_all()
        assert db.get(PurchaseOrder, po.id).status == POStatus.PLACED

    def test_order_found_by_po_number_when_not_created_by_us(self, client, db, world, fleetbase_env):
        po = placed_po_with_shipment(client, db, world)
        r = post_webhook(client, order_event("order.dispatched", order_id="order_manual", internal_id=po.po_number))
        assert r.json()["status"] == "processed"

    def test_unrelated_events_are_acknowledged_and_ignored(self, client, db, fleetbase_env):
        assert post_webhook(client, order_event("order.dispatched", order_id="order_other")).json()["status"] == "ignored"
        r = post_webhook(client, {"id": "evt_9", "event": "driver.location_changed", "data": {"id": "driver_1"}})
        assert r.status_code == 200 and r.json()["status"] == "ignored"

    def test_events_after_po_closed_by_hand_are_skipped_not_errors(self, client, db, world, fleetbase_env):
        po = placed_po_with_shipment(client, db, world, status=POStatus.DELIVERED)
        link_order(db, po)
        r = post_webhook(client, order_event("order.failed"))
        assert r.status_code == 200
        assert db.query(SupplyChainEvent).count() == 0


# ---------------------------------------------------------------- manual sync
class TestSync:
    def test_sync_pulls_status_and_position(self, client, db, world, fake_fleetbase):
        _, responses = fake_fleetbase
        po = placed_po_with_shipment(client, db, world)
        link_order(db, po)
        responses[("GET", "/v1/orders/order_abc")] = (200, {
            "id": "order_abc", "status": "dispatched",
            "driver_assigned": {"location": {"type": "Point", "coordinates": [77.45, 11.6]}}})

        r = client.post(f"/api/v1/purchase-orders/{po.id}/fleetbase-sync")
        assert r.status_code == 200, r.text
        assert r.json()["fleetbase_status"] == "dispatched"
        db.expire_all()
        assert db.get(PurchaseOrder, po.id).status == POStatus.IN_PROGRESS
        assert db.query(LocationPing).count() == 1

    def test_sync_requires_a_linked_order(self, client, db, world, fake_fleetbase):
        po = placed_po_with_shipment(client, db, world)
        assert client.post(f"/api/v1/purchase-orders/{po.id}/fleetbase-sync").status_code == 400
