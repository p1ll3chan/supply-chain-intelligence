"""Background jobs: transactional enqueue, claiming, tenant context, retries, the worker loop."""
import threading
from datetime import timedelta

import pytest

import app.jobs.handlers  # noqa: F401
from app import jobs, worker
from app.auth.tokens import utcnow
from app.models.component import Component
from app.models.tenancy import BackgroundJob, Organization, WorkerHeartbeat
from app.services.notifications.email import outbox
from app.tenancy import TenantContextMissing, get_tenant, set_tenant, system_scope
from tests.conftest import TestingSessionLocal, admin_engine

seen = []


@jobs.job("test.record")
def _record(db, payload):
    """Records the tenant it ran as and what it could see."""
    if payload.get("fail_times", 0) > len([s for s in seen if s[0] == "fail"]):
        seen.append(("fail", payload))
        raise RuntimeError("boom")
    seen.append(("ok", get_tenant(db), sorted(c.component_name for c in db.query(Component).all())))


@pytest.fixture(autouse=True)
def _reset():
    seen.clear()
    outbox.clear()
    yield


def _org(name):
    s = TestingSessionLocal()
    o = Organization(name=name, slug=name.lower(), default_currency="USD", timezone="UTC", settings={})
    s.add(o)
    s.commit()
    oid = o.id
    set_tenant(s, oid)
    s.add(Component(component_name=f"{name} part", component_category="x", quantity_required=1, unit="pcs",
                    required_date=utcnow()))
    s.commit()
    s.close()
    return oid


def _all_jobs():
    s = TestingSessionLocal()
    rows = [(j.kind, j.status, j.attempts, j.organization_id) for j in s.query(BackgroundJob).order_by(BackgroundJob.id)]
    s.close()
    return rows


def test_job_exists_only_if_the_transaction_commits(db):
    jobs.enqueue(db, "test.record")
    db.rollback()
    assert _all_jobs() == []
    jobs.enqueue(db, "test.record")
    db.commit()
    assert [r[:2] for r in _all_jobs()] == [("test.record", "queued")]


def test_job_runs_as_its_organization_and_sees_only_its_data():
    a, b = _org("Alpha"), _org("Beta")
    s = TestingSessionLocal()
    set_tenant(s, a)
    jobs.enqueue(s, "test.record")
    set_tenant(s, b)
    jobs.enqueue(s, "test.record")
    s.commit()
    s.close()
    w = TestingSessionLocal()          # the worker's session has no tenant of its own
    assert jobs.run_pending(w, "w1") == 2
    w.close()
    assert seen == [("ok", a, ["Alpha part"]), ("ok", b, ["Beta part"])]
    assert {r[1] for r in _all_jobs()} == {"done"}


def test_unknown_kind_is_refused(db):
    with pytest.raises(ValueError):
        jobs.enqueue(db, "no.such.job")


def test_failed_job_retries_with_backoff_then_succeeds(db):
    jobs.enqueue(db, "test.record", {"fail_times": 1})
    db.commit()
    w = TestingSessionLocal()
    jobs.run_pending(w, "w1")
    row = w.query(BackgroundJob).one()
    assert (row.status, row.attempts) == ("queued", 1) and "boom" in row.last_error
    assert row.run_at.replace(tzinfo=None) > utcnow().replace(tzinfo=None) + timedelta(seconds=5)
    assert jobs.run_pending(w, "w1") == 0            # not due yet
    row.run_at = utcnow() - timedelta(seconds=1)
    w.commit()
    jobs.run_pending(w, "w1")
    row = w.query(BackgroundJob).one()
    assert (row.status, row.attempts, row.last_error) == ("done", 2, None)
    w.close()


def test_job_is_dead_after_max_attempts(db):
    jobs.enqueue(db, "test.record", {"fail_times": 99}, max_attempts=2)
    db.commit()
    w = TestingSessionLocal()
    for _ in range(2):
        jobs.run_pending(w, "w1")
        w.query(BackgroundJob).update({BackgroundJob.run_at: utcnow() - timedelta(seconds=1)})
        w.commit()
    row = w.query(BackgroundJob).one()
    assert (row.status, row.attempts) == ("dead", 2)
    assert jobs.run_pending(w, "w1") == 0
    w.close()


def test_a_job_is_claimed_by_one_worker_only(db):
    jobs.enqueue(db, "test.record")
    db.commit()
    s1, s2 = TestingSessionLocal(), TestingSessionLocal()
    first = jobs.claim(s1, "w1")
    second = jobs.claim(s2, "w2")
    assert len(first) == 1 and second == []
    s1.close()
    s2.close()


def test_job_of_a_dead_worker_is_retried_after_its_lease(db):
    jobs.enqueue(db, "test.record")
    db.commit()
    s = TestingSessionLocal()
    [row] = jobs.claim(s, "crashed-worker")
    assert jobs.claim(s, "w2") == []
    row.locked_until = utcnow() - timedelta(seconds=1)   # lease ran out
    s.commit()
    assert jobs.run_pending(s, "w2") == 1
    assert s.query(BackgroundJob).one().status == "done"
    s.close()


def test_idempotency_key_prevents_duplicates(db):
    jobs.enqueue(db, "test.record", idempotency_key="k1")
    db.commit()
    jobs.enqueue(db, "test.record", idempotency_key="k1")
    db.commit()
    assert len(_all_jobs()) == 1
    s = TestingSessionLocal()
    assert jobs.enqueue_once(s, "test.record", "k1", organization_id=None) is False
    s.close()


def test_email_job_sends_notification_email(db):
    jobs.enqueue(db, "email.send", {"to": "a@example.com", "subject": "Hi", "body": "Body"})
    db.commit()
    w = TestingSessionLocal()
    jobs.run_pending(w, "w1")
    w.close()
    assert [(m.to, m.subject) for m in outbox] == [("a@example.com", "Hi")]


def test_worker_burst_runs_jobs_heartbeats_and_schedules_once(db, monkeypatch, tenant):
    monkeypatch.setattr(worker, "SessionLocal", TestingSessionLocal)
    from app.core.config import get_settings
    monkeypatch.setattr(get_settings(), "FLEETBASE_SYNC_SECONDS", 3600)
    jobs.enqueue(db, "test.record")
    db.commit()
    worker.work(burst=True, worker_id="w-test")
    worker.work(burst=True, worker_id="w-test-2")
    s = TestingSessionLocal()
    kinds = [j.kind for j in s.query(BackgroundJob).order_by(BackgroundJob.id)]
    assert kinds.count("fleetbase.sync_open") == 1        # two workers, one slot, one job
    assert seen and seen[0][1] == tenant["organization_id"]
    beats = {h.worker_id: h.jobs_done for h in s.query(WorkerHeartbeat)}
    assert beats == {"w-test": 2, "w-test-2": 0}     # the record job plus the scheduled sync
    s.close()


@pytest.mark.skipif(admin_engine is None, reason="real concurrency needs Postgres (TEST_DATABASE_URL)")
def test_concurrent_workers_never_run_a_job_twice(tenant):
    s = TestingSessionLocal()
    set_tenant(s, tenant["organization_id"])
    for _ in range(40):
        jobs.enqueue(s, "test.record")
    s.commit()
    s.close()
    counts = []

    def run(name):
        w = TestingSessionLocal()
        counts.append(jobs.run_pending(w, name))
        w.close()

    threads = [threading.Thread(target=run, args=(f"w{i}",)) for i in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert sum(counts) == 40 and len([x for x in seen if x[0] == "ok"]) == 40
    s = TestingSessionLocal()
    assert {j.status for j in s.query(BackgroundJob)} == {"done"}
    assert all(j.attempts == 1 for j in s.query(BackgroundJob))
    s.close()


def test_platform_jobs_run_in_system_scope():
    seen_scope = []

    @jobs.job("test.platform")
    def _platform(db, payload):
        seen_scope.append(db.query(Component).count())   # platform job: sees every organization
    _org("Gamma")
    s = TestingSessionLocal()
    jobs.enqueue(s, "test.platform", organization_id=None)
    s.commit()
    jobs.run_pending(s, "w1")
    s.close()
    assert seen_scope == [1]
