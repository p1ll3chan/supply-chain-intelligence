"""
Tenant isolation inside the ORM. See docs/MULTI_TENANCY.md.

Every SQLAlchemy session carries the organization it works for in `session.info`:

- Reads, bulk updates and deletes of tenant-owned models get `organization_id = <tenant>` added
  automatically, including joins, relationship loads and `session.get()`.
- New tenant-owned rows are stamped with the tenant; a row for another tenant, or a change of
  a row's organization, is refused at flush.
- A session with **no** tenant that touches a tenant-owned model raises `TenantContextMissing`
  (fail closed). Code that must work across tenants (webhook routing, background job fan-out,
  migrations) opts in explicitly with `system_scope()` and must stamp rows itself.
- On Postgres, the tenant is also set as `app.current_org` for the current transaction only
  (`set_config(..., true)`), which row-level security policies check. Transaction-local
  settings end at COMMIT/ROLLBACK, so a pooled connection never carries a tenant into the next
  request.
"""
from contextlib import contextmanager
from typing import Iterator, Optional

from sqlalchemy import event, inspect as sa_inspect, text
from sqlalchemy.orm import Session, with_loader_criteria

from app.models.tenancy import TenantOwned

ORG_KEY = "organization_id"
SYSTEM_KEY = "tenant_system"


class TenantContextMissing(RuntimeError):
    """A tenant-owned table was used without an organization (or an explicit system scope)."""


class CrossTenantWrite(RuntimeError):
    """A write would create or move a row into another organization."""


def get_tenant(db: Session) -> Optional[int]:
    return db.info.get(ORG_KEY)


def _is_system(db: Session) -> bool:
    return bool(db.info.get(SYSTEM_KEY))


def _set_pg(connection) -> None:
    session_info = getattr(connection, "_sci_session_info", None)
    org = session_info.get(ORG_KEY) if session_info else None
    system = bool(session_info.get(SYSTEM_KEY)) if session_info else False
    connection.execute(text("SELECT set_config('app.current_org', :o, true), set_config('app.system', :s, true)"),
                       {"o": "" if org is None else str(org), "s": "on" if system else "off"})


def set_tenant(db: Session, organization_id: int) -> None:
    db.info[ORG_KEY] = int(organization_id)
    db.info.pop(SYSTEM_KEY, None)
    _sync_connection_info(db)


@contextmanager
def tenant_scope(db: Session, organization_id: int) -> Iterator[Session]:
    """Temporarily work as one organization (background jobs, webhooks)."""
    saved = dict(db.info)
    set_tenant(db, organization_id)
    try:
        yield db
    finally:
        db.info.clear()
        db.info.update(saved)
        _sync_connection_info(db)


@contextmanager
def system_scope(db: Session) -> Iterator[Session]:
    """Work across organizations. Keep the block small and stamp organization_id explicitly."""
    saved = dict(db.info)
    db.info[SYSTEM_KEY] = True
    _sync_connection_info(db)
    try:
        yield db
    finally:
        db.info.clear()
        db.info.update(saved)
        _sync_connection_info(db)


def _sync_connection_info(db: Session) -> None:
    if db.in_transaction():
        conn = db.connection()
        conn._sci_session_info = db.info
        if conn.dialect.name == "postgresql":
            _set_pg(conn)


def _touches_tenant_data(state) -> bool:
    for mapper in state.all_mappers:
        if issubclass(mapper.class_, TenantOwned):
            return True
    return False


@event.listens_for(Session, "do_orm_execute")
def _scope_statements(state) -> None:
    if not (state.is_select or state.is_update or state.is_delete):
        return
    if not _touches_tenant_data(state):
        return
    db = state.session
    if _is_system(db):
        return
    org = get_tenant(db)
    if org is None:
        raise TenantContextMissing(
            "Tenant-owned data was queried without an organization. Use set_tenant()/tenant_scope(), "
            "or system_scope() for deliberate cross-organization work.")
    state.statement = state.statement.options(
        with_loader_criteria(TenantOwned, lambda cls: cls.organization_id == org, include_aliases=True))


@event.listens_for(Session, "before_flush")
def _guard_writes(db: Session, flush_context, instances) -> None:
    system = _is_system(db)
    org = get_tenant(db)
    for obj in db.new:
        if not isinstance(obj, TenantOwned):
            continue
        if system:
            if obj.organization_id is None:
                raise CrossTenantWrite(f"{type(obj).__name__} created in system scope without organization_id.")
            continue
        if org is None:
            raise TenantContextMissing(f"{type(obj).__name__} created without an organization.")
        if obj.organization_id is None:
            obj.organization_id = org
        elif obj.organization_id != org:
            raise CrossTenantWrite(f"{type(obj).__name__} belongs to another organization.")
        _check_references(db, obj)
    if system:
        return
    for obj in list(db.dirty) + list(db.deleted):
        if not isinstance(obj, TenantOwned):
            continue
        history = sa_inspect(obj).attrs.organization_id.history
        if history.has_changes() and history.deleted and history.deleted[0] is not None:
            raise CrossTenantWrite(f"{type(obj).__name__} cannot move to another organization.")
        if org is None:
            raise TenantContextMissing(f"{type(obj).__name__} changed without an organization.")
        if obj.organization_id not in (None, org):
            raise CrossTenantWrite(f"{type(obj).__name__} belongs to another organization.")
        if obj in db.dirty:
            _check_references(db, obj)


def _check_references(db: Session, obj) -> None:
    """Every reference from this row to tenant-owned data must point at a row this tenant can see.

    Stops a client-supplied id (e.g. another organization's supplier_id in a request body) from
    linking rows across organizations even where a service never loads the referenced row.
    """
    state = sa_inspect(obj)
    mapper = state.mapper
    for rel in mapper.relationships:
        if rel.direction.name != "MANYTOONE" or not issubclass(rel.mapper.class_, TenantOwned):
            continue
        for column in rel.local_columns:
            key = mapper.get_property_by_column(column).key
            value = getattr(obj, key)
            if value is None:
                continue
            if not state.pending and not state.attrs[key].history.has_changes():
                continue
            target = rel.mapper.class_
            # The mapped attribute, not the Table column: only ORM entities get tenant criteria.
            pk = getattr(target, rel.mapper.get_property_by_column(rel.mapper.primary_key[0]).key)
            with db.no_autoflush:
                visible = db.query(pk).filter(pk == value).first()
            if visible is None:
                raise CrossTenantWrite(f"{mapper.class_.__name__}.{key}={value} does not refer to a "
                                       f"{target.__name__} in this organization.")


@event.listens_for(Session, "after_begin")
def _start_transaction(db: Session, transaction, connection) -> None:
    connection._sci_session_info = db.info
    if connection.dialect.name == "postgresql":
        _set_pg(connection)
