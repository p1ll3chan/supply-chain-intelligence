"""exact money, PO currency, exchange rates (Phase 6)

- Prices and totals move from floating point to NUMERIC(18,4). Postgres converts each value
  exactly as stored (double precision -> numeric); nothing is dropped.
- Every purchase order gets its own `currency`, copied from the quotation it was created
  from (or the organization's default currency when that is missing or not a valid ISO 4217
  code). Before this, the currency was looked up through the quotation on every read.
- Currency codes on quotations and listings are normalised to upper-case ISO 4217.
- International identity fields: suppliers.country / suppliers.tax_id, buyer_profiles.tax_id /
  buyer_profiles.delivery_country (all optional). Suppliers with a GSTIN are marked country IN.
- New tenant table `exchange_rates` (row-level security on Postgres, like 0004/0005) and
  snapshot columns on purchase_orders: org_currency, fx_rate, fx_rate_date, total_value_org.
  Existing POs get no snapshot: we don't know the rate that applied when they were made,
  and inventing one would be worse than leaving it empty.

Downgrade converts the amounts back to floating point (rounding to double precision) and
drops the new columns and table.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-23 11:02:10.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

from app.core.money import CURRENCIES


revision: str = '0006'
down_revision: Union[str, None] = '0005'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

MONEY = sa.Numeric(precision=18, scale=4)
RULE = ("current_setting('app.system', true) = 'on' "
        "OR organization_id = NULLIF(current_setting('app.current_org', true), '')::integer")


def _valid(code, fallback):
    c = (code or "").strip().upper()
    return c if c in CURRENCIES else fallback


def _backfill_currencies(conn) -> None:
    org_default = {oid: _valid(cur, "USD") for oid, cur in
                   conn.execute(sa.text("SELECT id, default_currency FROM organizations"))}
    quote_currency = {}
    for qid, oid, cur in conn.execute(sa.text("SELECT id, organization_id, currency FROM supplier_quotations")):
        fixed = _valid(cur, org_default.get(oid, "USD"))
        quote_currency[qid] = fixed
        if fixed != cur:
            conn.execute(sa.text("UPDATE supplier_quotations SET currency = :c WHERE id = :i"), {"c": fixed, "i": qid})
    for lid, oid, cur in conn.execute(sa.text("SELECT id, organization_id, currency FROM supplier_listings")):
        fixed = _valid(cur, org_default.get(oid, "USD"))
        if fixed != cur:
            conn.execute(sa.text("UPDATE supplier_listings SET currency = :c WHERE id = :i"), {"c": fixed, "i": lid})
    for pid, oid, qid in conn.execute(sa.text("SELECT id, organization_id, quotation_id FROM purchase_orders")):
        conn.execute(sa.text("UPDATE purchase_orders SET currency = :c WHERE id = :i"),
                     {"c": quote_currency.get(qid) or org_default.get(oid, "USD"), "i": pid})


def upgrade() -> None:
    op.create_table('exchange_rates',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('base_currency', sa.String(length=3), nullable=False),
    sa.Column('quote_currency', sa.String(length=3), nullable=False),
    sa.Column('rate', sa.Numeric(precision=20, scale=10), nullable=False),
    sa.Column('effective_date', sa.Date(), nullable=False),
    sa.Column('source', sa.String(length=120), nullable=False),
    sa.Column('created_by_user_id', sa.Integer(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('organization_id', sa.Integer(), nullable=False),
    sa.ForeignKeyConstraint(['created_by_user_id'], ['users.id'], name=op.f('exchange_rates_created_by_user_id_fkey'), ondelete='SET NULL'),
    sa.ForeignKeyConstraint(['organization_id'], ['organizations.id'], name=op.f('exchange_rates_organization_id_fkey'), ondelete='RESTRICT'),
    sa.PrimaryKeyConstraint('id', name=op.f('exchange_rates_pkey')),
    sa.UniqueConstraint('organization_id', 'base_currency', 'quote_currency', 'effective_date', name='uq_exchange_rates_org_pair_date')
    )
    with op.batch_alter_table('exchange_rates', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_exchange_rates_organization_id'), ['organization_id'], unique=False)

    # 1. New PO columns, nullable while they are filled in
    with op.batch_alter_table('purchase_orders', schema=None) as batch_op:
        batch_op.add_column(sa.Column('currency', sa.String(length=3), nullable=True))
        batch_op.add_column(sa.Column('org_currency', sa.String(length=3), nullable=True))
        batch_op.add_column(sa.Column('fx_rate', sa.Numeric(precision=20, scale=10), nullable=True))
        batch_op.add_column(sa.Column('fx_rate_date', sa.Date(), nullable=True))
        batch_op.add_column(sa.Column('total_value_org', MONEY, nullable=True))

    # 2. Copy each PO's currency from its quotation; normalise codes
    _backfill_currencies(op.get_bind())

    # 3. Exact amounts; PO currency becomes required
    with op.batch_alter_table('purchase_orders', schema=None) as batch_op:
        batch_op.alter_column('currency', existing_type=sa.String(length=3), nullable=False)
        batch_op.alter_column('unit_price', existing_type=sa.FLOAT(), type_=MONEY, existing_nullable=False)
        batch_op.alter_column('total_value', existing_type=sa.FLOAT(), type_=MONEY, existing_nullable=False)
    with op.batch_alter_table('supplier_listings', schema=None) as batch_op:
        batch_op.alter_column('price', existing_type=sa.FLOAT(), type_=MONEY, existing_nullable=True)
        batch_op.alter_column('currency', existing_type=sa.String(), type_=sa.String(length=3), existing_nullable=False)
    with op.batch_alter_table('supplier_quotations', schema=None) as batch_op:
        batch_op.alter_column('price', existing_type=sa.FLOAT(), type_=MONEY, existing_nullable=False)
        batch_op.alter_column('currency', existing_type=sa.String(), type_=sa.String(length=3), existing_nullable=False)

    with op.batch_alter_table('suppliers', schema=None) as batch_op:
        batch_op.add_column(sa.Column('country', sa.String(length=2), nullable=True))
        batch_op.add_column(sa.Column('tax_id', sa.String(length=40), nullable=True))
        batch_op.create_index(batch_op.f('ix_suppliers_country'), ['country'], unique=False)
    with op.batch_alter_table('buyer_profiles', schema=None) as batch_op:
        batch_op.add_column(sa.Column('tax_id', sa.String(length=40), nullable=True))
        batch_op.add_column(sa.Column('delivery_country', sa.String(length=2), nullable=True))
    # A GSTIN is only issued in India
    op.execute("UPDATE suppliers SET country = 'IN' WHERE gstin IS NOT NULL AND gstin <> ''")

    if op.get_bind().dialect.name == "postgresql":
        op.execute("ALTER TABLE exchange_rates ENABLE ROW LEVEL SECURITY")
        op.execute("ALTER TABLE exchange_rates FORCE ROW LEVEL SECURITY")
        op.execute(f"CREATE POLICY tenant_isolation ON exchange_rates USING ({RULE}) WITH CHECK ({RULE})")


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP POLICY IF EXISTS tenant_isolation ON exchange_rates")
    with op.batch_alter_table('buyer_profiles', schema=None) as batch_op:
        batch_op.drop_column('delivery_country')
        batch_op.drop_column('tax_id')
    with op.batch_alter_table('suppliers', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_suppliers_country'))
        batch_op.drop_column('tax_id')
        batch_op.drop_column('country')
    with op.batch_alter_table('supplier_quotations', schema=None) as batch_op:
        batch_op.alter_column('currency', existing_type=sa.String(length=3), type_=sa.String(), existing_nullable=False)
        batch_op.alter_column('price', existing_type=MONEY, type_=sa.FLOAT(), existing_nullable=False)
    with op.batch_alter_table('supplier_listings', schema=None) as batch_op:
        batch_op.alter_column('currency', existing_type=sa.String(length=3), type_=sa.String(), existing_nullable=False)
        batch_op.alter_column('price', existing_type=MONEY, type_=sa.FLOAT(), existing_nullable=True)
    with op.batch_alter_table('purchase_orders', schema=None) as batch_op:
        batch_op.alter_column('total_value', existing_type=MONEY, type_=sa.FLOAT(), existing_nullable=False)
        batch_op.alter_column('unit_price', existing_type=MONEY, type_=sa.FLOAT(), existing_nullable=False)
        batch_op.drop_column('total_value_org')
        batch_op.drop_column('fx_rate_date')
        batch_op.drop_column('fx_rate')
        batch_op.drop_column('org_currency')
        batch_op.drop_column('currency')
    with op.batch_alter_table('exchange_rates', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_exchange_rates_organization_id'))
    op.drop_table('exchange_rates')
