"""
Put an organization on a plan (platform operators; not exposed over the API).

Usage (from backend/):  python scripts/set_plan.py <org-slug> <plan>
                        python scripts/set_plan.py --list

For contracts invoiced outside the payment provider (enterprise deals, trials, pilots).
Organizations paying online are changed by the provider's webhooks instead; a manual change
to one of them is overwritten by the provider's next event.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import app.models  # noqa: E402,F401
from app.billing import plans  # noqa: E402
from app.billing.events import set_plan_manually  # noqa: E402
from app.database.session import SessionLocal  # noqa: E402
from app.models.tenancy import Organization  # noqa: E402
from app.tenancy import system_scope  # noqa: E402

if sys.argv[1:] == ["--list"]:
    for p in plans().values():
        print(f"{p.code:14} {p.name:14} {p.description}")
    sys.exit(0)
if len(sys.argv) != 3:
    sys.exit(__doc__)
slug, code = sys.argv[1], sys.argv[2]
if code not in plans():
    sys.exit(f"Unknown plan {code!r}. Choose one of: {', '.join(plans())}")
db = SessionLocal()
try:
    with system_scope(db):
        org = db.query(Organization).filter(Organization.slug == slug).first()
    if org is None:
        sys.exit(f"No organization with slug {slug!r}.")
    before = org.plan
    set_plan_manually(db, org.id, code, actor="scripts/set_plan.py")
    print(f"{org.name}: {before} -> {code}")
finally:
    db.close()
