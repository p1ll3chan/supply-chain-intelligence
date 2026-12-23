"""row-level security on tenant tables (Postgres only)

A second line of defence behind the ORM scoping: even SQL that bypasses the ORM sees only the
organization in `app.current_org`, which the app sets per transaction. `FORCE` makes the policy
apply to the table owner too. Superusers and roles with BYPASSRLS still bypass it, so the API
must connect as an ordinary role (docs/MULTI_TENANCY.md).

`app.system = 'on'` (set per transaction by system_scope() and by migrations) allows
deliberate cross-organization work such as webhook routing.

On SQLite this migration does nothing.

Revision ID: 0004
Revises: 0003
"""
from typing import Sequence, Union

from alembic import op

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TENANT_TABLES = (
    "agent_runs", "buyer_profiles", "components", "suppliers", "documents", "document_chunks",
    "inventory_profiles", "rfqs", "supplier_components", "supplier_listings", "supplier_scores",
    "supplier_quotations", "purchase_orders", "procurement_documents", "shipments",
    "supply_chain_events", "communication_messages", "integration_event_receipts",
    "location_pings", "prediction_history",
)

RULE = ("current_setting('app.system', true) = 'on' "
        "OR organization_id = NULLIF(current_setting('app.current_org', true), '')::integer")


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    for t in TENANT_TABLES:
        op.execute(f"ALTER TABLE {t} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant_isolation ON {t} USING ({RULE}) WITH CHECK ({RULE})")


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    for t in TENANT_TABLES:
        op.execute(f"DROP POLICY IF EXISTS tenant_isolation ON {t}")
        op.execute(f"ALTER TABLE {t} NO FORCE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE {t} DISABLE ROW LEVEL SECURITY")
