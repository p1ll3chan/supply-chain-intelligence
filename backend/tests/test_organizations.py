"""
Organizations, membership, invitations and role-based access control.
"""
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient

from app.auth.permissions import ROLE_PERMISSIONS, Perm
from app.auth.tokens import utcnow
from app.models.tenancy import AuditLog, Organization, OrganizationInvitation, Role
from tests.test_auth import last_token, login, register


def signed_in(make, addr):
    c = make()
    register(c, addr)
    assert login(c, addr).status_code == 200
    return c


def org_with(make, owner_email, name="Acme Manufacturing"):
    c = signed_in(make, owner_email)
    r = c.post("/api/v1/organizations", json={"name": name, "country": "in", "default_currency": "inr",
                                              "timezone": "Asia/Kolkata"})
    assert r.status_code == 201, r.text
    return c, r.json()


def add_member(make, owner, addr, role):
    """Invite addr with role, register and accept. Returns the member's client and membership id."""
    r = owner.post("/api/v1/organizations/current/invitations", json={"email": addr, "role": role})
    assert r.status_code == 201, r.text
    member = signed_in(make, addr)
    r = member.post("/api/v1/invitations/accept", json={"token": last_token(addr, "accept-invitation")})
    assert r.status_code == 200, r.text
    mid = next(m["membership_id"] for m in owner.get("/api/v1/organizations/current/members").json()
               if m["email"] == addr)
    return member, mid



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


# --- organizations ---------------------------------------------------------------------------

def test_old_zone_names_from_browsers_are_stored_by_current_name(new_client, monkeypatch):
    """Chrome reports India as "Asia/Calcutta"; slim server images don't have that name at all."""
    from app.core import timezones
    monkeypatch.setattr(timezones, "AVAILABLE", timezones.AVAILABLE - set(timezones.LEGACY))
    c = signed_in(new_client, "zones@example.com")
    r = c.post("/api/v1/organizations", json={"name": "Zone Co", "country": "IN", "default_currency": "INR",
                                              "timezone": "Asia/Calcutta"})
    assert r.status_code == 201, r.text
    assert r.json()["timezone"] == "Asia/Kolkata"
    r = c.patch("/api/v1/organizations/current", json={"timezone": "Asia/Saigon"})
    assert r.status_code == 200 and r.json()["timezone"] == "Asia/Ho_Chi_Minh"
    assert c.patch("/api/v1/organizations/current", json={"timezone": "Mars/Olympus"}).status_code == 422


def test_create_organization_makes_creator_owner(new_client):
    c, org = org_with(new_client, "founder@example.com")
    assert org["role"] == Role.OWNER and set(org["permissions"]) == set(ROLE_PERMISSIONS[Role.OWNER])
    assert (org["country"], org["default_currency"], org["timezone"]) == ("IN", "INR", "Asia/Kolkata")
    assert org["slug"] == "acme-manufacturing"
    me = c.get("/api/v1/auth/me").json()
    assert me["active_organization_id"] == org["id"] and me["memberships"][0]["role"] == Role.OWNER


def test_slugs_stay_unique(new_client):
    _, a = org_with(new_client, "a1@example.com", "Same Name")
    _, b = org_with(new_client, "b1@example.com", "Same Name")
    assert a["slug"] != b["slug"]


@pytest.mark.parametrize("field,value", [("default_currency", "RUPEE"), ("timezone", "Mars/Base"),
                                         ("country", "India"), ("measurement_system", "furlongs")])
def test_organization_fields_are_validated(new_client, field, value):
    c = signed_in(new_client, "v@example.com")
    assert c.post("/api/v1/organizations", json={"name": "Valid Co", field: value}).status_code == 422


def test_unverified_user_cannot_create_organization(new_client, settings):
    c = new_client()
    register(c, "unv@example.com", verify=False)
    settings.REQUIRE_EMAIL_VERIFICATION = False          # let them sign in...
    login(c, "unv@example.com")
    settings.REQUIRE_EMAIL_VERIFICATION = True           # ...but creating needs a confirmed address
    assert c.post("/api/v1/organizations", json={"name": "Nope Ltd"}).status_code == 403


def test_endpoints_need_an_active_organization(new_client):
    c = signed_in(new_client, "noorg@example.com")
    assert c.get("/api/v1/organizations/current").status_code == 409


def test_update_settings(new_client):
    c, _ = org_with(new_client, "set@example.com")
    r = c.patch("/api/v1/organizations/current", json={"name": "Acme Mfg GmbH", "country": "DE",
                                                        "default_currency": "EUR", "timezone": "Europe/Berlin"})
    assert r.status_code == 200 and r.json()["default_currency"] == "EUR" and r.json()["name"] == "Acme Mfg GmbH"


# --- invitations -----------------------------------------------------------------------------

def test_invitation_flow(new_client, db):
    owner, org = org_with(new_client, "own@example.com")
    member, _ = add_member(new_client, owner, "buyer@example.com", Role.PROCUREMENT_OFFICER)
    cur = member.get("/api/v1/organizations/current").json()
    assert cur["id"] == org["id"] and cur["role"] == Role.PROCUREMENT_OFFICER
    assert owner.get("/api/v1/organizations/current/invitations").json() == []   # accepted: no longer pending
    assert db.query(AuditLog).filter_by(action="invitation.accepted", organization_id=org["id"]).count() == 1


def test_invitation_token_is_single_use_and_bound_to_the_email(new_client):
    owner, _ = org_with(new_client, "own2@example.com")
    owner.post("/api/v1/organizations/current/invitations", json={"email": "right@example.com", "role": "VIEWER"})
    token = last_token("right@example.com", "accept-invitation")
    wrong = signed_in(new_client, "wrong@example.com")
    assert wrong.post("/api/v1/invitations/accept", json={"token": token}).status_code == 403
    right = signed_in(new_client, "right@example.com")
    assert right.post("/api/v1/invitations/accept", json={"token": token}).status_code == 200
    assert right.post("/api/v1/invitations/accept", json={"token": token}).status_code == 400


def test_invitation_preview_names_the_organization_and_changes_nothing(new_client):
    owner, org = org_with(new_client, "own7@example.com")
    owner.post("/api/v1/organizations/current/invitations", json={"email": "peek@example.com", "role": "VIEWER"})
    token = last_token("peek@example.com", "accept-invitation")
    assert new_client().post("/api/v1/invitations/preview", json={"token": token}).status_code == 401
    other = signed_in(new_client, "other7@example.com")
    r = other.post("/api/v1/invitations/preview", json={"token": token})
    assert r.status_code == 200 and r.json()["for_you"] is False
    invitee = signed_in(new_client, "peek@example.com")
    r = invitee.post("/api/v1/invitations/preview", json={"token": token}).json()
    assert (r["organization_name"], r["role"], r["for_you"]) == (org["name"], "VIEWER", True)
    assert invitee.get("/api/v1/auth/me").json()["memberships"] == []      # preview did not join
    assert invitee.post("/api/v1/invitations/preview", json={"token": "x" * 43}).status_code == 400


def test_expired_and_revoked_invitations_are_refused(new_client, db):
    owner, _ = org_with(new_client, "own3@example.com")
    owner.post("/api/v1/organizations/current/invitations", json={"email": "late@example.com", "role": "VIEWER"})
    late_token = last_token("late@example.com", "accept-invitation")
    inv = db.query(OrganizationInvitation).filter_by(email="late@example.com").one()
    inv.expires_at = utcnow() - timedelta(seconds=1)
    db.commit()
    assert signed_in(new_client, "late@example.com").post(
        "/api/v1/invitations/accept", json={"token": late_token}).status_code == 400

    r = owner.post("/api/v1/organizations/current/invitations", json={"email": "rev@example.com", "role": "VIEWER"})
    rev_token = last_token("rev@example.com", "accept-invitation")
    assert owner.delete(f"/api/v1/organizations/current/invitations/{r.json()['id']}").status_code == 200
    assert signed_in(new_client, "rev@example.com").post(
        "/api/v1/invitations/accept", json={"token": rev_token}).status_code == 400


def test_reinviting_replaces_the_pending_invitation(new_client):
    owner, _ = org_with(new_client, "own4@example.com")
    owner.post("/api/v1/organizations/current/invitations", json={"email": "again@example.com", "role": "VIEWER"})
    first = last_token("again@example.com", "accept-invitation")
    owner.post("/api/v1/organizations/current/invitations", json={"email": "again@example.com", "role": "ADMIN"})
    c = signed_in(new_client, "again@example.com")
    assert c.post("/api/v1/invitations/accept", json={"token": first}).status_code == 400
    r = c.post("/api/v1/invitations/accept", json={"token": last_token("again@example.com", "accept-invitation")})
    assert r.json()["role"] == Role.ADMIN


def test_cannot_invite_existing_member(new_client):
    owner, _ = org_with(new_client, "own5@example.com")
    r = owner.post("/api/v1/organizations/current/invitations", json={"email": "own5@example.com", "role": "VIEWER"})
    assert r.status_code == 409


# --- role-based access -----------------------------------------------------------------------

ENDPOINT_PERMISSIONS = [
    ("patch", "/api/v1/organizations/current", {"name": "Renamed Co"}, Perm.ORG_MANAGE),
    ("get", "/api/v1/organizations/current/members", None, Perm.MEMBERS_VIEW),
    ("get", "/api/v1/organizations/current/invitations", None, Perm.MEMBERS_MANAGE),
    ("post", "/api/v1/organizations/current/invitations", {"email": "x@example.com", "role": "VIEWER"},
     Perm.MEMBERS_MANAGE),
    ("get", "/api/v1/organizations/current/audit-log", None, Perm.AUDIT_VIEW),
]


@pytest.mark.parametrize("role", [r for r in Role.ALL if r != Role.OWNER])
def test_each_role_gets_exactly_its_permissions(new_client, role):
    owner, _ = org_with(new_client, f"o-{role.lower()}@example.com")
    member, _ = add_member(new_client, owner, f"m-{role.lower()}@example.com", role)
    for method, path, body, perm in ENDPOINT_PERMISSIONS:
        r = getattr(member, method)(path, **({"json": body} if body else {}))
        allowed = perm in ROLE_PERMISSIONS[role]
        assert (r.status_code < 400) == allowed, f"{role} {method.upper()} {path}: {r.status_code} {r.text}"
        if not allowed:
            assert r.status_code == 403


def test_role_table_matches_the_specification():
    p = ROLE_PERMISSIONS
    assert Perm.ORG_BILLING in p[Role.OWNER] and Perm.ORG_BILLING not in p[Role.ADMIN]
    assert {Perm.PO_APPROVE, Perm.RFQ_MANAGE, Perm.BOM_MANAGE} <= p[Role.PROCUREMENT_MANAGER]
    assert Perm.PO_APPROVE not in p[Role.PROCUREMENT_OFFICER] and Perm.PO_CREATE in p[Role.PROCUREMENT_OFFICER]
    assert {Perm.INVENTORY_MANAGE, Perm.ROQ_MANAGE} <= p[Role.INVENTORY_MANAGER]
    assert Perm.PO_CREATE not in p[Role.INVENTORY_MANAGER]
    assert p[Role.LOGISTICS_MANAGER] - p[Role.VIEWER] == {Perm.LOGISTICS_MANAGE}
    assert all(not perm.endswith(("manage", "create", "approve", "run", "use", "send", "billing", "delete"))
               for perm in p[Role.VIEWER])


def test_role_change_and_owner_rules(new_client):
    owner, _ = org_with(new_client, "o@example.com")
    admin, admin_mid = add_member(new_client, owner, "admin@example.com", Role.ADMIN)
    _, viewer_mid = add_member(new_client, owner, "viewer@example.com", Role.VIEWER)
    owner_mid = next(m["membership_id"] for m in owner.get("/api/v1/organizations/current/members").json()
                     if m["email"] == "o@example.com")

    path = "/api/v1/organizations/current/members/{}"
    assert admin.patch(path.format(viewer_mid), json={"role": "INVENTORY_MANAGER"}).status_code == 200
    assert admin.patch(path.format(viewer_mid), json={"role": "OWNER"}).status_code == 403      # admins can't make owners
    assert admin.patch(path.format(owner_mid), json={"role": "VIEWER"}).status_code == 403      # or demote owners
    assert admin.delete(path.format(owner_mid)).status_code == 403
    assert owner.patch(path.format(admin_mid), json={"role": "OWNER"}).status_code == 200       # owners can


def test_last_owner_cannot_leave_or_step_down(new_client):
    owner, _ = org_with(new_client, "solo@example.com")
    mid = owner.get("/api/v1/organizations/current/members").json()[0]["membership_id"]
    path = f"/api/v1/organizations/current/members/{mid}"
    assert owner.patch(path, json={"role": "ADMIN"}).status_code == 409
    assert owner.delete(path).status_code == 409
    _, second = add_member(new_client, owner, "co@example.com", Role.ADMIN)
    owner.patch(f"/api/v1/organizations/current/members/{second}", json={"role": "OWNER"})
    assert owner.patch(path, json={"role": "ADMIN"}).status_code == 200                       # now allowed


def test_removed_member_loses_access_immediately(new_client):
    owner, _ = org_with(new_client, "o2@example.com")
    member, mid = add_member(new_client, owner, "gone@example.com", Role.PROCUREMENT_MANAGER)
    assert member.get("/api/v1/organizations/current").status_code == 200
    assert owner.delete(f"/api/v1/organizations/current/members/{mid}").status_code == 200
    assert member.get("/api/v1/organizations/current").status_code in (403, 409)


def test_member_can_leave(new_client):
    owner, _ = org_with(new_client, "o3@example.com")
    member, mid = add_member(new_client, owner, "leaver@example.com", Role.VIEWER)   # viewers can't manage...
    assert member.delete(f"/api/v1/organizations/current/members/{mid}").status_code == 200  # ...but can leave
    assert len(owner.get("/api/v1/organizations/current/members").json()) == 1


# --- several organizations and isolation between them ----------------------------------------

def test_one_user_in_two_organizations_switches_between_them(new_client):
    a_owner, a = org_with(new_client, "a-owner@example.com", "Org A")
    b_owner, b = org_with(new_client, "b-owner@example.com", "Org B")
    user, _ = add_member(new_client, a_owner, "both@example.com", Role.VIEWER)
    b_owner.post("/api/v1/organizations/current/invitations", json={"email": "both@example.com", "role": "ADMIN"})
    user.post("/api/v1/invitations/accept", json={"token": last_token("both@example.com", "accept-invitation")})

    assert {m["organization_name"]: m["role"] for m in user.get("/api/v1/auth/me").json()["memberships"]} == \
        {"Org A": "VIEWER", "Org B": "ADMIN"}
    assert user.get("/api/v1/organizations/current").json()["name"] == "Org B"
    user.post("/api/v1/auth/active-organization", json={"organization_id": a["id"]})
    cur = user.get("/api/v1/organizations/current").json()
    assert cur["name"] == "Org A" and cur["role"] == "VIEWER"
    assert user.patch("/api/v1/organizations/current", json={"name": "Hacked"}).status_code == 403  # viewer in A


def test_cannot_switch_into_an_organization_you_do_not_belong_to(new_client):
    _, a = org_with(new_client, "ia@example.com", "Org A")
    outsider = signed_in(new_client, "out@example.com")
    for org_id in (a["id"], 99999):
        r = outsider.post("/api/v1/auth/active-organization", json={"organization_id": org_id})
        assert r.status_code == 404                                       # same answer: no probing


def test_cannot_touch_another_organizations_members_or_invitations(new_client):
    a_owner, _ = org_with(new_client, "xa@example.com", "Org A")
    b_owner, _ = org_with(new_client, "xb@example.com", "Org B")
    b_mid = b_owner.get("/api/v1/organizations/current/members").json()[0]["membership_id"]
    b_inv = b_owner.post("/api/v1/organizations/current/invitations",
                         json={"email": "inv@example.com", "role": "VIEWER"}).json()["id"]
    assert a_owner.patch(f"/api/v1/organizations/current/members/{b_mid}", json={"role": "VIEWER"}).status_code == 404
    assert a_owner.delete(f"/api/v1/organizations/current/members/{b_mid}").status_code == 404
    assert a_owner.delete(f"/api/v1/organizations/current/invitations/{b_inv}").status_code == 404
    assert [m["email"] for m in a_owner.get("/api/v1/organizations/current/members").json()] == ["xa@example.com"]


def test_audit_log_is_per_organization(new_client):
    a_owner, a = org_with(new_client, "la@example.com", "Org A")
    b_owner, b = org_with(new_client, "lb@example.com", "Org B")
    a_owner.patch("/api/v1/organizations/current", json={"name": "Org A2"})
    a_actions = {e["action"] for e in a_owner.get("/api/v1/organizations/current/audit-log").json()}
    b_actions = {e["action"] for e in b_owner.get("/api/v1/organizations/current/audit-log").json()}
    assert "organization.updated" in a_actions and "organization.updated" not in b_actions


def test_suspended_organization_is_locked(new_client, db):
    owner, org = org_with(new_client, "susp@example.com")
    db.get(Organization, org["id"]).status = "suspended"
    db.commit()
    assert owner.get("/api/v1/organizations/current").status_code == 403
    assert owner.post("/api/v1/auth/active-organization", json={"organization_id": org["id"]}).status_code == 403
