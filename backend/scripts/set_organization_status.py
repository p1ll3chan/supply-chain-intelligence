"""
Suspend or reactivate an organization (platform operators only; not exposed over the API).

Usage (from backend/):  python scripts/set_organization_status.py <slug> suspended|active
A suspended organization's members can still sign in, but every request inside it gets 403.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app.models  # noqa: E402,F401
from app.database.session import SessionLocal  # noqa: E402
from app.models.tenancy import Organization  # noqa: E402
from app.services import audit  # noqa: E402

if len(sys.argv) != 3 or sys.argv[2] not in ("suspended", "active"):
    sys.exit(__doc__)
db = SessionLocal()
org = db.query(Organization).filter(Organization.slug == sys.argv[1]).first()
if org is None:
    sys.exit(f"No organization with slug {sys.argv[1]!r}.")
old, org.status = org.status, sys.argv[2]
audit.record(db, f"organization.{'suspended' if org.status == 'suspended' else 'reactivated'}",
             organization_id=org.id, details={"from": old, "by": "platform operator"})
db.commit()
print(f"{org.name} ({org.slug}): {old} -> {org.status}")
