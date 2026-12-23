"""
Accounts and sessions: registration, verification, login, lockout, rate limits, CSRF, session
expiry and revocation, password change and reset, account deletion.
"""
import re
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.auth.tokens import utcnow
from app.core.config import get_settings
from app.models.tenancy import AuditLog, User, UserSession
from app.services.notifications import email

PASSWORD = "plenty-long-passphrase-42"


def last_token(to: str, kind: str) -> str:
    """Token from the most recent captured email to this address with this link kind."""
    for msg in reversed(email.outbox):
        m = re.search(rf"#{kind}\?token=([\w-]+)", msg.body)
        if msg.to == to and m:
            return m.group(1)
    raise AssertionError(f"no {kind} email to {to}")


def register(c: TestClient, addr: str, password: str = PASSWORD, verify: bool = True):
    r = c.post("/api/v1/auth/register", json={"email": addr, "password": password, "full_name": "Test User"})
    assert r.status_code == 202, r.text
    if verify:
        assert c.post("/api/v1/auth/verify-email", json={"token": last_token(addr, "verify-email")}).status_code == 200
    return r


def login(c: TestClient, addr: str, password: str = PASSWORD):
    r = c.post("/api/v1/auth/login", json={"email": addr, "password": password})
    if r.status_code == 200:
        c.headers["X-CSRF-Token"] = r.json()["csrf_token"]
    return r



@pytest.fixture()
def client():
    """Signed-out client: these tests create their own accounts and organizations."""
    from app.database.session import get_db
    from app.main import app
    from tests.conftest import override_get_db
    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture()
def db():
    """Unscoped session for inspecting account tables (users, sessions, tokens)."""
    from tests.conftest import TestingSessionLocal
    session = TestingSessionLocal()
    try:
        yield session
    finally:
        session.close()


# --- registration and verification -----------------------------------------------------------

def test_register_verify_login_and_me(client):
    register(client, "Asha@Example.com ", verify=False)
    assert login(client, "asha@example.com").status_code == 403            # not verified yet
    token = last_token("asha@example.com", "verify-email")
    assert client.post("/api/v1/auth/verify-email", json={"token": token}).status_code == 200
    assert client.post("/api/v1/auth/verify-email", json={"token": token}).status_code == 400  # single use

    r = login(client, "ASHA@example.com")
    assert r.status_code == 200
    assert r.json()["user"]["email"] == "asha@example.com" and r.json()["user"]["email_verified"]
    cookie = r.headers["set-cookie"].lower()
    assert "sci_session=" in cookie and "httponly" in cookie and "samesite=lax" in cookie
    me = client.get("/api/v1/auth/me").json()
    assert me["user"]["full_name"] == "Test User" and me["memberships"] == []


def test_password_hash_is_not_the_password(client, db):
    register(client, "h@example.com")
    stored = db.query(User).filter_by(email="h@example.com").one().password_hash
    assert stored.startswith("scrypt$") and PASSWORD not in stored


def test_register_does_not_reveal_existing_accounts(client, db):
    register(client, "dup@example.com")
    r = register(client, "dup@example.com", password="another-long-passphrase", verify=False)
    assert r.json()["message"].startswith("If the address can receive mail")
    assert db.query(User).filter_by(email="dup@example.com").count() == 1
    assert "already exists" in email.outbox[-1].body          # the real owner is told instead


@pytest.mark.parametrize("bad", ["short", "aaaaaaaaaaaaaaaa", "weakuser-passphrase"])
def test_weak_passwords_are_rejected(client, bad):
    r = client.post("/api/v1/auth/register", json={"email": "weakuser@example.com", "password": bad})
    assert r.status_code == 422


def test_invalid_email_rejected(client):
    assert client.post("/api/v1/auth/register", json={"email": "not-an-email", "password": PASSWORD}).status_code == 422


# --- login security --------------------------------------------------------------------------

def test_wrong_password_and_unknown_email_look_the_same(client):
    register(client, "same@example.com")
    a = login(client, "same@example.com", "wrong-password-123")
    b = login(client, "nobody@example.com", "wrong-password-123")
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json()


def test_account_locks_after_repeated_failures(client, settings):
    settings.LOGIN_MAX_FAILURES = 3
    register(client, "lock@example.com")
    for _ in range(3):
        assert login(client, "lock@example.com", "wrong-password-123").status_code == 401
    assert login(client, "lock@example.com").status_code == 423           # right password, still locked


def test_reset_password_unlocks_account(client, settings):
    settings.LOGIN_MAX_FAILURES = 2
    register(client, "unlock@example.com")
    for _ in range(2):
        login(client, "unlock@example.com", "wrong-password-123")
    client.post("/api/v1/auth/forgot-password", json={"email": "unlock@example.com"})
    token = last_token("unlock@example.com", "reset-password")
    assert client.post("/api/v1/auth/reset-password",
                       json={"token": token, "new_password": "brand-new-passphrase-9"}).status_code == 200
    assert login(client, "unlock@example.com", "brand-new-passphrase-9").status_code == 200


def test_auth_endpoints_are_rate_limited(client, settings):
    settings.AUTH_RATE_LIMIT_PER_MINUTE = 3
    codes = [login(client, "rl@example.com", "whatever-password").status_code for _ in range(5)]
    assert codes[:3] == [401, 401, 401] and codes[3:] == [429, 429]


# --- sessions and CSRF -----------------------------------------------------------------------

def test_unauthenticated_requests_are_rejected(client):
    assert client.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/organizations/current").status_code == 401


def test_csrf_required_for_cookie_requests_that_change_data(client):
    register(client, "csrf@example.com")
    login(client, "csrf@example.com")
    csrf = client.headers.pop("X-CSRF-Token")
    assert client.patch("/api/v1/auth/me", json={"full_name": "X"}).status_code == 403
    assert client.patch("/api/v1/auth/me", json={"full_name": "X"},
                        headers={"X-CSRF-Token": "forged-token-value"}).status_code == 403
    assert client.patch("/api/v1/auth/me", json={"full_name": "X"},
                        headers={"X-CSRF-Token": csrf}).status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 200              # reads need no CSRF token


def test_bearer_token_works_without_csrf(client, new_client):
    register(client, "bearer@example.com")
    login(client, "bearer@example.com")
    token = client.cookies.get("sci_session")
    api = new_client()
    r = api.patch("/api/v1/auth/me", json={"full_name": "API"}, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200 and r.json()["user"]["full_name"] == "API"


def test_logout_revokes_the_session(client, new_client):
    register(client, "out@example.com")
    login(client, "out@example.com")
    token = client.cookies.get("sci_session")
    assert client.post("/api/v1/auth/logout").status_code == 200
    other = new_client()
    assert other.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_expired_and_idle_sessions_are_rejected(client, db):
    register(client, "exp@example.com")
    login(client, "exp@example.com")
    assert client.get("/api/v1/auth/me").status_code == 200
    s = db.query(UserSession).one()
    s.expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    assert client.get("/api/v1/auth/me").status_code == 401

    login(client, "exp@example.com")
    s = db.query(UserSession).filter(UserSession.revoked_at.is_(None)).order_by(UserSession.id.desc()).first()
    s.last_seen_at = utcnow() - timedelta(hours=get_settings().SESSION_IDLE_HOURS + 1)
    db.commit()
    assert client.get("/api/v1/auth/me").status_code == 401


def test_list_and_revoke_other_sessions(client, new_client):
    register(client, "multi@example.com")
    login(client, "multi@example.com")
    laptop = new_client()
    login(laptop, "multi@example.com")
    sessions = client.get("/api/v1/auth/sessions").json()
    assert len(sessions) == 2 and sum(s["current"] for s in sessions) == 1
    other_id = next(s["id"] for s in sessions if not s["current"])
    assert client.delete(f"/api/v1/auth/sessions/{other_id}").status_code == 200
    assert laptop.get("/api/v1/auth/me").status_code == 401
    assert client.get("/api/v1/auth/me").status_code == 200


def test_logout_all(client, new_client):
    register(client, "all@example.com")
    login(client, "all@example.com")
    phone = new_client()
    login(phone, "all@example.com")
    assert client.post("/api/v1/auth/logout-all").status_code == 200
    assert phone.get("/api/v1/auth/me").status_code == 401


def test_session_token_is_stored_hashed(client, db):
    register(client, "hash@example.com")
    login(client, "hash@example.com")
    token = client.cookies.get("sci_session")
    assert db.query(UserSession).filter(UserSession.token_hash == token).count() == 0


# --- passwords -------------------------------------------------------------------------------

def test_change_password_keeps_this_session_and_ends_others(client, new_client):
    register(client, "chg@example.com")
    login(client, "chg@example.com")
    tablet = new_client()
    login(tablet, "chg@example.com")
    assert client.post("/api/v1/auth/change-password", json={
        "current_password": "wrong-password-xx", "new_password": "next-long-passphrase-1"}).status_code == 400
    assert client.post("/api/v1/auth/change-password", json={
        "current_password": PASSWORD, "new_password": "next-long-passphrase-1"}).status_code == 200
    assert client.get("/api/v1/auth/me").status_code == 200
    assert tablet.get("/api/v1/auth/me").status_code == 401
    assert login(new_client(), "chg@example.com").status_code == 401
    assert login(new_client(), "chg@example.com", "next-long-passphrase-1").status_code == 200


def test_password_reset_flow(client, new_client, db):
    register(client, "reset@example.com")
    login(client, "reset@example.com")
    assert client.post("/api/v1/auth/forgot-password", json={"email": "reset@example.com"}).status_code == 202
    token = last_token("reset@example.com", "reset-password")
    anon = new_client()
    assert anon.post("/api/v1/auth/reset-password",
                     json={"token": token, "new_password": "short"}).status_code == 422
    assert anon.post("/api/v1/auth/reset-password",
                     json={"token": token, "new_password": "fresh-long-passphrase-7"}).status_code == 200
    assert anon.post("/api/v1/auth/reset-password",
                     json={"token": token, "new_password": "fresh-long-passphrase-8"}).status_code == 400
    assert client.get("/api/v1/auth/me").status_code == 401             # old sessions ended
    assert login(new_client(), "reset@example.com", "fresh-long-passphrase-7").status_code == 200
    assert db.query(AuditLog).filter_by(action="user.password_reset").count() == 1


def test_forgot_password_for_unknown_email_sends_nothing(client):
    r = client.post("/api/v1/auth/forgot-password", json={"email": "ghost@example.com"})
    assert r.status_code == 202 and email.outbox == []


def test_expired_reset_token_is_rejected(client, db):
    register(client, "late@example.com")
    client.post("/api/v1/auth/forgot-password", json={"email": "late@example.com"})
    token = last_token("late@example.com", "reset-password")
    from app.models.tenancy import AuthToken
    row = db.query(AuthToken).filter_by(purpose="reset_password").one()
    row.expires_at = utcnow() - timedelta(minutes=1)
    db.commit()
    assert client.post("/api/v1/auth/reset-password",
                       json={"token": token, "new_password": "fresh-long-passphrase-7"}).status_code == 400


def test_new_reset_link_retires_the_previous_one(client):
    register(client, "twice@example.com")
    client.post("/api/v1/auth/forgot-password", json={"email": "twice@example.com"})
    first = last_token("twice@example.com", "reset-password")
    client.post("/api/v1/auth/forgot-password", json={"email": "twice@example.com"})
    assert client.post("/api/v1/auth/reset-password",
                       json={"token": first, "new_password": "fresh-long-passphrase-7"}).status_code == 400


# --- account deletion ------------------------------------------------------------------------

def test_delete_account(client, new_client, db):
    register(client, "bye@example.com")
    login(client, "bye@example.com")
    assert client.request("DELETE", "/api/v1/auth/me", json={"password": "wrong-password-1"}).status_code == 400
    assert client.request("DELETE", "/api/v1/auth/me", json={"password": PASSWORD}).status_code == 200
    user = db.query(User).filter(User.email.like("deleted-user-%")).one()
    assert user.deleted_at is not None and user.password_hash is None and user.full_name is None
    assert login(new_client(), "bye@example.com").status_code == 401
    # The address can be used again for a new account.
    register(new_client(), "bye@example.com")


def test_sole_owner_cannot_delete_account(client):
    register(client, "boss@example.com")
    login(client, "boss@example.com")
    client.post("/api/v1/organizations", json={"name": "Boss Ltd"})
    r = client.request("DELETE", "/api/v1/auth/me", json={"password": PASSWORD})
    assert r.status_code == 409 and r.json()["detail"]["organizations"] == ["Boss Ltd"]
