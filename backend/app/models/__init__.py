"""Importing this package registers every model on Base.metadata (used by Alembic)."""
from app.models import (  # noqa: F401
    buyer,
    component,
    document,
    inventory,
    procurement_document,
    purchase_order,
    quotation,
    rfq,
    score,
    shipment,
    supplier,
    supply_chain_event,
    tenancy,
)
