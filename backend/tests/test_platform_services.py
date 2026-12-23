"""Phase 5 services: Redis rate limits, file storage, notifications, request ids, metrics, health."""
import io
import os
import uuid

import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from app.auth import ratelimit
from app.core.config import get_settings
from app.main import app
from app.models.tenancy import Notification, Organization, OrganizationMembership, Role, User
from app.storage import LocalStorage, StorageError, get_storage
from tests.conftest import TestingSessionLocal

REDIS_URL = os.environ.get("TEST_REDIS_URL", "")
S3 = {k: os.environ.get(f"TEST_S3_{k}", "") for k in ("ENDPOINT_URL", "ACCESS_KEY_ID", "SECRET_ACCESS_KEY")}


@pytest.fixture()
def local_storage(tmp_path, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "STORAGE_BACKEND", "local")
    monkeypatch.setattr(s, "STORAGE_LOCAL_PATH", str(tmp_path / "files"))
    get_storage.cache_clear()
    yield tmp_path / "files"
    get_storage.cache_clear()


@pytest.fixture()
def s3_storage(monkeypatch):
    if not S3["ENDPOINT_URL"]:
        pytest.skip("set TEST_S3_ENDPOINT_URL, TEST_S3_ACCESS_KEY_ID, TEST_S3_SECRET_ACCESS_KEY")
    import boto3
    bucket = f"sci-test-{uuid.uuid4().hex[:10]}"
    client = boto3.client("s3", endpoint_url=S3["ENDPOINT_URL"], region_name="us-east-1",
                          aws_access_key_id=S3["ACCESS_KEY_ID"], aws_secret_access_key=S3["SECRET_ACCESS_KEY"])
    client.create_bucket(Bucket=bucket)
    s = get_settings()
    for k, v in {"STORAGE_BACKEND": "s3", "S3_BUCKET": bucket, "S3_ENDPOINT_URL": S3["ENDPOINT_URL"],
                 "S3_ACCESS_KEY_ID": S3["ACCESS_KEY_ID"], "S3_SECRET_ACCESS_KEY": S3["SECRET_ACCESS_KEY"]}.items():
        monkeypatch.setattr(s, k, v)
    get_storage.cache_clear()
    yield client, bucket
    get_storage.cache_clear()
    for obj in client.list_objects_v2(Bucket=bucket).get("Contents", []):
        client.delete_object(Bucket=bucket, Key=obj["Key"])
    client.delete_bucket(Bucket=bucket)


def bom_xlsx(name="Brake Pad") -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(["component_name", "component_category", "quantity_required", "unit", "required_date"])
    ws.append([name, "Brakes", 100, "pcs", "2027-03-01"])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def upload(c, data, name="bom.xlsx"):
    return c.post("/api/v1/components/import", files={"file": (name, data, "application/vnd.ms-excel")})


def second_org_client(email="other@example.com", role=Role.OWNER):
    from tests.test_tenant_isolation import member_client, new_org
    org_id = new_org(f"Other {uuid.uuid4().hex[:6]}")
    return member_client(org_id, email, role), org_id


# --- Redis rate limiting ---------------------------------------------------------------------

@pytest.mark.skipif(not REDIS_URL, reason="set TEST_REDIS_URL to test against a real Redis")
def test_redis_limits_are_shared_between_processes(monkeypatch):
    import redis
    from app.core.redis_client import get_redis
    monkeypatch.setattr(get_settings(), "REDIS_URL", REDIS_URL)
    get_redis.cache_clear()
    key = f"test:{uuid.uuid4().hex}"
    one, two = ratelimit.RedisRateLimiter(redis.Redis.from_url(REDIS_URL)), ratelimit.RedisRateLimiter(redis.Redis.from_url(REDIS_URL))
    assert [one.hit(key, 3), two.hit(key, 3), one.hit(key, 3)] == [True, True, True]
    assert two.hit(key, 3) is False                       # the 4th hit is refused, whichever process sees it
    assert ratelimit.limiter.hit(f"{key}:via-facade", 1) is True
    assert ratelimit.limiter.hit(f"{key}:via-facade", 1) is False
    get_redis.cache_clear()


def test_limiter_falls_back_to_memory_when_redis_is_down(monkeypatch):
    from app.core.redis_client import get_redis
    monkeypatch.setattr(get_settings(), "REDIS_URL", "redis://127.0.0.1:1/0")   # nothing listens there
    get_redis.cache_clear()
    key = f"down:{uuid.uuid4().hex}"
    assert ratelimit.limiter.hit(key, 1) is True
    assert ratelimit.limiter.hit(key, 1) is False         # still limited, by the in-process fallback
    get_redis.cache_clear()


# --- storage ---------------------------------------------------------------------------------

def test_local_storage_refuses_keys_outside_its_folder(tmp_path):
    store = LocalStorage(str(tmp_path))
    with pytest.raises(StorageError):
        store.put("../escape.txt", b"x", "text/plain")


def _file_roundtrip_and_isolation(client):
    r = upload(client, bom_xlsx())
    assert r.status_code == 201, r.text
    files = client.get("/api/v1/files?purpose=bom_import").json()
    assert len(files) == 1 and files[0]["filename"] == "bom.xlsx"
    got = client.get(f"/api/v1/files/{files[0]['id']}/download")
    assert got.status_code == 200 and "attachment" in got.headers["content-disposition"]
    other, _ = second_org_client()
    assert other.get("/api/v1/files").json() == []
    assert other.get(f"/api/v1/files/{files[0]['id']}/download").status_code == 404
    other.close()
    return files[0], got.content


def test_bom_upload_is_kept_and_only_its_organization_can_download_it(client, local_storage, tenant):
    data = bom_xlsx()
    row, content = _file_roundtrip_and_isolation(client)
    assert content == data
    stored = list(local_storage.rglob("bom.xlsx"))
    assert len(stored) == 1 and f"org/{tenant['organization_id']}/bom_import/" in stored[0].as_posix()


def test_tampered_file_fails_its_integrity_check(client, local_storage):
    upload(client, bom_xlsx())
    [path] = list(local_storage.rglob("bom.xlsx"))
    path.write_bytes(b"tampered")
    fid = client.get("/api/v1/files").json()[0]["id"]
    assert client.get(f"/api/v1/files/{fid}/download").status_code == 502


def test_oversized_upload_is_refused(client, local_storage, monkeypatch):
    monkeypatch.setattr(get_settings(), "MAX_UPLOAD_MB", 0)
    assert upload(client, bom_xlsx()).status_code == 413
    assert client.get("/api/v1/components").json() == []      # nothing imported either


def test_files_work_on_s3(client, s3_storage, tenant):
    s3, bucket = s3_storage
    data = bom_xlsx()
    row, content = _file_roundtrip_and_isolation(client)
    assert content == data
    keys = [o["Key"] for o in s3.list_objects_v2(Bucket=bucket)["Contents"]]
    assert len(keys) == 1 and keys[0].startswith(f"org/{tenant['organization_id']}/bom_import/")
    get_storage().check()


# --- notifications ---------------------------------------------------------------------------

def _add_member(org_id, email, role):
    s = TestingSessionLocal()
    u = User(email=email)
    s.add(u)
    s.flush()
    s.add(OrganizationMembership(user_id=u.id, organization_id=org_id, role=role))
    s.commit()
    uid = u.id
    s.close()
    return uid


def _setup_po(client, db):
    from tests.test_tenant_isolation import QUOTE
    from datetime import date
    from app.models.component import Component
    comp = Component(component_name="Gear", component_category="x", quantity_required=10, unit="pcs",
                     required_date=date(2027, 1, 1))
    db.add(comp)
    db.commit()
    sid = client.post(f"/api/v1/components/{comp.id}/discover-suppliers").json()[0]["supplier_id"]
    rfq = client.post("/api/v1/rfqs", json={"component_id": comp.id, "supplier_id": sid, "quantity_requested": 10}).json()
    client.post(f"/api/v1/rfqs/{rfq['id']}/send")
    q = client.post(f"/api/v1/rfqs/{rfq['id']}/response", json=QUOTE).json()
    return client.post("/api/v1/purchase-orders", json={
        "component_id": comp.id, "supplier_id": sid, "quotation_id": q["id"], "quantity": 10, "unit_price": 5,
        "required_inventory_date": "2027-01-01T00:00:00Z"}).json()


def test_new_po_notifies_approvers_only_and_queues_their_emails(client, db, tenant):
    from app.models.tenancy import BackgroundJob
    approver = _add_member(tenant["organization_id"], "approver@example.com", Role.PROCUREMENT_MANAGER)
    viewer = _add_member(tenant["organization_id"], "viewer@example.com", Role.VIEWER)
    po = _setup_po(client, db)
    s = TestingSessionLocal()
    from app.tenancy import system_scope
    with system_scope(s):
        to = {n.user_id for n in s.query(Notification).filter_by(kind="po.needs_approval")}
    assert to == {tenant["user_id"], approver} and viewer not in to
    emails = [j.payload["to"] for j in s.query(BackgroundJob).filter_by(kind="email.send")]
    assert sorted(emails) == ["approver@example.com", "owner@tests.example"]
    s.close()
    body = client.get("/api/v1/notifications").json()
    assert body["unread"] == 1 and body["items"][0]["title"] == f"{po['po_number']} needs approval"


def test_delivery_problem_notifies_logistics(client, db, tenant):
    logistics = _add_member(tenant["organization_id"], "logi@example.com", Role.LOGISTICS_MANAGER)
    po = _setup_po(client, db)
    client.post(f"/api/v1/purchase-orders/{po['id']}/events",
                json={"event_type": "TRANSIT_DELAY", "payload": {"delay_days": 3, "reason": "Highway closed"}})
    client.post(f"/api/v1/purchase-orders/{po['id']}/events", json={"event_type": "SHIPMENT_DISPATCHED", "payload": {}})
    s = TestingSessionLocal()
    from app.tenancy import system_scope
    with system_scope(s):
        rows = s.query(Notification).filter_by(kind="delivery.problem").all()
    s.close()
    assert {n.user_id for n in rows} == {tenant["user_id"], logistics}       # dispatch is not a problem
    assert rows[0].body == "Highway closed"


def test_notifications_are_private_to_each_member(client, db, tenant):
    _setup_po(client, db)
    mine = client.get("/api/v1/notifications").json()["items"][0]["id"]
    from tests.test_tenant_isolation import member_client
    colleague = member_client(tenant["organization_id"], "colleague@example.com", Role.VIEWER)
    assert colleague.get("/api/v1/notifications").json() == {"unread": 0, "items": []}
    assert colleague.post(f"/api/v1/notifications/{mine}/read").status_code == 404
    colleague.close()
    other, _ = second_org_client()
    assert other.post(f"/api/v1/notifications/{mine}/read").status_code == 404
    other.close()
    read = client.post(f"/api/v1/notifications/{mine}/read").json()
    assert read["read_at"] is not None and (read["read_at"].endswith("Z") or "+00:00" in read["read_at"])
    assert client.get("/api/v1/notifications").json()["unread"] == 0
    _setup_po(client, db)
    assert client.post("/api/v1/notifications/read-all").json() == {"marked_read": 1}


# --- request ids, metrics, health -------------------------------------------------------------

def test_every_response_has_a_request_id_and_valid_ids_are_kept(client):
    r = client.get("/api/v1/health")
    assert len(r.headers["X-Request-ID"]) == 32
    assert client.get("/api/v1/health", headers={"X-Request-ID": "trace-abc-12345"}).headers["X-Request-ID"] == "trace-abc-12345"
    bad = client.get("/api/v1/health", headers={"X-Request-ID": "x\nInjected: yes"}).headers["X-Request-ID"]
    assert bad != "x\nInjected: yes" and len(bad) == 32


def test_metrics_count_requests_by_route_template(client, monkeypatch):
    client.get("/api/v1/purchase-orders/12345")
    text = client.get("/api/v1/metrics").text
    assert 'route="/purchase-orders/{po_id}"' in text and "12345" not in text
    assert "sci_jobs{" in text and "sci_workers_alive" in text
    monkeypatch.setattr(get_settings(), "METRICS_TOKEN", "metrics-secret")
    assert client.get("/api/v1/metrics").status_code == 401
    assert client.get("/api/v1/metrics", headers={"Authorization": "Bearer metrics-secret"}).status_code == 200


def test_health_live_and_ready(client, local_storage):
    assert client.get("/api/v1/health/live").json() == {"status": "alive"}
    r = client.get("/api/v1/health/ready")
    assert r.status_code == 200 and r.json()["checks"]["database"] == "ok"
    assert r.json()["checks"]["storage"] == "ok" and r.json()["checks"]["workers"].startswith("none")


def test_ready_fails_when_a_configured_dependency_is_down(client, local_storage, monkeypatch):
    from app.core.redis_client import get_redis
    monkeypatch.setattr(get_settings(), "REDIS_URL", "redis://127.0.0.1:1/0")
    get_redis.cache_clear()
    r = client.get("/api/v1/health/ready")
    get_redis.cache_clear()
    assert r.status_code == 503 and r.json()["checks"]["redis"].startswith("error")


def test_new_member_is_announced_to_admins_but_not_to_themselves(new_client):
    from tests.test_organizations import add_member, org_with
    owner, org = org_with(new_client, "boss@example.com")
    member, _ = add_member(new_client, owner, "joiner@example.com", Role.ADMIN)
    assert [n["title"] for n in owner.get("/api/v1/notifications").json()["items"]] == \
        ["Test User joined Acme Manufacturing"]
    assert member.get("/api/v1/notifications").json()["items"] == []
