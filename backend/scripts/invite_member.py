"""
Create an invitation link for an organization (platform operators; not exposed over the API).

Usage (from backend/):  python scripts/invite_member.py <org-slug> <email> [ROLE]

Use it to give the first person access to an organization that has no members yet, such as
the one created from existing data by migration 0002, or the seeded demo organization.
The person opens the printed link, signs up or signs in with that email address, and accepts.
ROLE defaults to OWNER. The link is printed, not emailed, and expires like any invitation.
"""
import os
import sys
from datetime import timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app.models  # noqa: E402,F401
from app.auth.tokens import hash_token, new_token, utcnow  # noqa: E402
from app.core.config import get_settings  # noqa: E402
from app.database.session import SessionLocal  # noqa: E402
from app.models.tenancy import Organization, OrganizationInvitation, Role  # noqa: E402
from app.services import audit  # noqa: E402

if len(sys.argv) not in (3, 4):
    sys.exit(__doc__)
slug, email = sys.argv[1], sys.argv[2].strip().lower()
role = sys.argv[3].upper() if len(sys.argv) == 4 else Role.OWNER
if role not in Role.ALL:
    sys.exit(f"Unknown role {role!r}. Choose one of: {', '.join(Role.ALL)}")
if "@" not in email:
    sys.exit("Give a valid email address.")

settings = get_settings()
db = SessionLocal()
org = db.query(Organization).filter(Organization.slug == slug).first()
if org is None:
    sys.exit(f"No organization with slug {slug!r}.")
now = utcnow()
db.query(OrganizationInvitation).filter(   # one pending invitation per address
    OrganizationInvitation.organization_id == org.id, OrganizationInvitation.email == email,
    OrganizationInvitation.accepted_at.is_(None), OrganizationInvitation.revoked_at.is_(None),
).update({OrganizationInvitation.revoked_at: now})
token = new_token()
inv = OrganizationInvitation(organization_id=org.id, email=email, role=role, token_hash=hash_token(token),
                             expires_at=now + timedelta(days=settings.INVITATION_TTL_DAYS))
db.add(inv)
db.flush()
audit.record(db, "invitation.created", organization_id=org.id, entity_type="invitation", entity_id=inv.id,
             details={"email": email, "role": role, "by": "platform operator"})
db.commit()
print(f"Invitation for {email} to join {org.name} as {role} "
      f"(expires in {settings.INVITATION_TTL_DAYS} days):\n\n"
      f"  {settings.PUBLIC_APP_URL}/#accept-invitation?token={token}\n")
