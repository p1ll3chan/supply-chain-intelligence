import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api } from '../api/client'
import type { Delivery, DeliveriesResponse, FleetbaseStatus, FleetDriver, GeoPoint, PoBrief } from '../api/types'
import { DeliveryMap } from './DeliveryMap'
import { ErrorMessage } from './ErrorMessage'
import { LoadingSpinner } from './LoadingSpinner'
import { Badge, Card, EmptyState, PageHeader, ScoreBar, Stat, formatDate, formatNumber, type Tone } from './ui'
import { AlertIcon, CheckIcon } from './icons'
import { useSession } from '../auth/session'

const REFRESH_MS = 15_000
const WAREHOUSE_KEY = 'sci.lastDropoff'

type Panel = 'deliveries' | 'drivers' | 'ready'

const STATUS: Record<Delivery['tracking']['status'], { label: string; tone: Tone }> = {
  PENDING: { label: 'Awaiting dispatch', tone: 'neutral' },
  IN_TRANSIT: { label: 'In transit', tone: 'accent' },
  STALLED: { label: 'Stalled', tone: 'danger' },
  ARRIVED: { label: 'Delivered', tone: 'success' },
}

function ago(iso: string | null | undefined): string {
  if (!iso) return 'never'
  const s = Math.max(0, Math.round((Date.now() - new Date(iso).getTime()) / 1000))
  if (s < 60) return `${s}s ago`
  if (s < 3600) return `${Math.round(s / 60)} min ago`
  return `${Math.round(s / 3600)} h ago`
}

function etaText(d: Delivery): string {
  const t = d.tracking
  if (t.status === 'ARRIVED') return 'Delivered'
  if (!t.eta) return 'No ETA yet'
  const eta = new Date(t.eta)
  const sameDay = eta.toDateString() === new Date().toDateString()
  return `ETA ${sameDay ? eta.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' }) : formatDate(t.eta)}`
}

function slackText(days: number | null): { text: string; tone: Tone } | null {
  if (days === null) return null
  const hours = Math.round(Math.abs(days) * 24)
  const span = hours < 48 ? `${hours} h` : `${Math.round(Math.abs(days))} days`
  return days >= 0 ? { text: `${span} before it's needed`, tone: 'success' } : { text: `${span} late`, tone: 'danger' }
}

function readWarehouse(): { name: string; latitude: string; longitude: string } | null {
  try {
    const raw = localStorage.getItem(WAREHOUSE_KEY)
    return raw ? JSON.parse(raw) : null
  } catch {
    return null
  }
}

function saveWarehouse(value: { name: string; latitude: string; longitude: string }) {
  try {
    localStorage.setItem(WAREHOUSE_KEY, JSON.stringify(value))
  } catch {
    /* storage unavailable: nothing to remember */
  }
}

// ------------------------------------------------------------------ page
export function DeliveriesPage() {
  // Shipments, drivers, dispatch and Fleetbase actions all need logistics.manage
  const manage = useSession().can('logistics.manage')
  const [data, setData] = useState<DeliveriesResponse | null>(null)
  const [status, setStatus] = useState<FleetbaseStatus | null>(null)
  const [drivers, setDrivers] = useState<FleetDriver[]>([])
  const [driversError, setDriversError] = useState<string | null>(null)
  const [error, setError] = useState<string | null>(null)
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [panel, setPanel] = useState<Panel>('deliveries')
  const [focus, setFocus] = useState<GeoPoint | null>(null)
  const [lastLoaded, setLastLoaded] = useState<string | null>(null)

  // Shipment setup (Ready to ship)
  const [shipPo, setShipPo] = useState<PoBrief | null>(null)
  const [pickMode, setPickMode] = useState<'origin' | 'destination' | null>(null)
  const [draft, setDraft] = useState<{ origin: GeoPoint | null; destination: GeoPoint | null }>({
    origin: null,
    destination: null,
  })
  const pickHandler = useRef<((p: GeoPoint) => void) | null>(null)

  const load = useCallback(async () => {
    try {
      const [deliveries, fb] = await Promise.all([api.getDeliveries(), api.getFleetbaseStatus().catch(() => null)])
      setData(deliveries)
      setStatus(fb)
      setError(null)
      setLastLoaded(new Date().toISOString())
    } catch (e: any) {
      setError(e.message)
    }
  }, [])

  const loadDrivers = useCallback(async () => {
    try {
      setDrivers(await api.getDrivers())
      setDriversError(null)
    } catch (e: any) {
      setDriversError(e.message)
    }
  }, [])

  useEffect(() => {
    load()
    const id = window.setInterval(load, REFRESH_MS)
    return () => window.clearInterval(id)
  }, [load])

  useEffect(() => {
    if (!status?.configured) return
    loadDrivers()
    const id = window.setInterval(loadDrivers, REFRESH_MS)
    return () => window.clearInterval(id)
  }, [status?.configured, loadDrivers])

  const deliveries = useMemo(() => data?.deliveries ?? [], [data])
  const ready = useMemo(() => data?.ready_to_ship ?? [], [data])
  const selected = deliveries.find((d) => d.purchase_order_id === selectedId) ?? null

  const counts = useMemo(() => {
    const c = { IN_TRANSIT: 0, STALLED: 0, PENDING: 0, ARRIVED: 0 }
    deliveries.forEach((d) => (c[d.tracking.status] += 1))
    return c
  }, [deliveries])

  const onPick = useCallback((p: GeoPoint) => pickHandler.current?.(p), [])
  const onSelect = useCallback((poId: number) => {
    setSelectedId(poId)
    setPanel('deliveries')
  }, [])

  const header = (
    <PageHeader
      title="Deliveries"
      description="Every inbound delivery on one live map. Fleetbase runs drivers, dispatch and GPS underneath."
      actions={
        <div className="sync-status">
          {status?.configured ? (
            <>
              <span className={`live-dot ${status.autosync.running ? 'on' : ''}`} aria-hidden="true" />
              <span>
                {status.autosync.running
                  ? `Live · syncing every ${status.autosync.interval_seconds}s`
                  : 'Auto-sync off'}
                {' · updated '}
                {ago(lastLoaded)}
              </span>
              {status.console_url && (
                <a className="btn btn-secondary btn-sm" href={status.console_url} target="_blank" rel="noreferrer">
                  Open Fleetbase
                </a>
              )}
            </>
          ) : (
            <span className="muted">Fleetbase not connected</span>
          )}
          <button className="btn btn-secondary btn-sm" onClick={load}>
            Refresh
          </button>
        </div>
      }
    />
  )

  if (!data && !error) {
    return (
      <section data-testid="deliveries-section">
        {header}
        <LoadingSpinner label="Loading deliveries..." />
      </section>
    )
  }

  return (
    <section data-testid="deliveries-section">
      {header}
      {error && <ErrorMessage message={error} onRetry={load} />}
      {status && !status.configured && (
        <div className="callout callout-info">
          <span className="callout-icon">
            <AlertIcon />
          </span>
          <p className="callout-text">
            Connect Fleetbase to dispatch drivers and see live positions: set FLEETBASE_API_URL and
            FLEETBASE_API_KEY in backend/.env (see docs/FLEETBASE.md). Shipments you track by hand still show here.
          </p>
        </div>
      )}
      {status?.autosync.last_error && (
        <div className="callout callout-warning" role="status">
          <span className="callout-icon">
            <AlertIcon />
          </span>
          <p className="callout-text">Last background sync had a problem: {status.autosync.last_error}</p>
        </div>
      )}

      <div className="stat-grid">
        <Stat label="In transit" value={counts.IN_TRANSIT} tone={counts.IN_TRANSIT ? 'accent' : undefined} />
        <Stat label="Stalled" value={counts.STALLED} tone={counts.STALLED ? 'danger' : undefined} />
        <Stat label="Awaiting dispatch" value={counts.PENDING} />
        <Stat label="Ready to ship" value={ready.length} hint="Placed orders with no delivery yet" />
      </div>

      <div className="deliveries-layout">
        <Card flush className="deliveries-side">
          <div className="segmented" role="tablist" aria-label="Delivery panels">
            {(
              [
                ['deliveries', `Deliveries (${deliveries.length})`],
                ['drivers', `Drivers (${drivers.length})`],
                ['ready', `Ready to ship (${ready.length})`],
              ] as const
            ).map(([key, label]) => (
              <button
                key={key}
                role="tab"
                aria-selected={panel === key}
                className={panel === key ? 'active' : ''}
                onClick={() => setPanel(key)}
              >
                {label}
              </button>
            ))}
          </div>

          {panel === 'deliveries' && (
            <DeliveryList deliveries={deliveries} selectedId={selectedId} onSelect={setSelectedId} manage={manage} />
          )}
          {panel === 'drivers' && (
            <DriversPanel
              configured={!!status?.configured}
              drivers={drivers}
              error={driversError}
              onFocus={setFocus}
              onAdded={loadDrivers}
              manage={manage}
            />
          )}
          {panel === 'ready' && (
            <ReadyToShip
              pos={ready}
              active={shipPo}
              manage={manage}
              onStart={(po) => {
                setShipPo(po)
                setPickMode(null)
                setDraft({ origin: null, destination: null })
              }}
            />
          )}
        </Card>

        <div className="deliveries-main">
          <Card flush className="map-card">
            {pickMode && (
              <div className="map-hint" role="status">
                Click the map to set the {pickMode === 'origin' ? 'pickup' : 'dropoff'}.
                <button className="btn btn-secondary btn-sm" onClick={() => setPickMode(null)}>
                  Cancel
                </button>
              </div>
            )}
            <DeliveryMap
              deliveries={deliveries}
              drivers={panel === 'drivers' ? drivers : []}
              selectedId={selectedId}
              onSelect={onSelect}
              draft={panel === 'ready' && shipPo ? draft : undefined}
              pickMode={pickMode}
              onPick={onPick}
              focus={focus}
            />
            <div className="map-legend">
              <span><i className="map-pin pin-pickup" /> Pickup</span>
              <span><i className="map-pin pin-dropoff" /> Dropoff</span>
              <span><i className="map-pin pin-vehicle" /> Vehicle</span>
              <span><i className="legend-dash" /> Straight line, not the road route</span>
            </div>
          </Card>

          {panel === 'ready' && shipPo && manage ? (
            <ShipForm
              po={shipPo}
              fleetbaseReady={!!status?.configured}
              pickMode={pickMode}
              setPickMode={setPickMode}
              onDraft={setDraft}
              registerPick={(fn) => (pickHandler.current = fn)}
              onCancel={() => {
                setShipPo(null)
                setPickMode(null)
              }}
              onDone={async (poId) => {
                setShipPo(null)
                setPickMode(null)
                await load()
                setSelectedId(poId)
                setPanel('deliveries')
              }}
            />
          ) : selected ? (
            <DeliveryDetail
              key={selected.shipment_id}
              delivery={selected}
              drivers={drivers}
              status={status}
              onChanged={load}
              manage={manage}
            />
          ) : (
            deliveries.length > 0 && <p className="muted">Pick a delivery on the map or in the list for details.</p>
          )}
        </div>
      </div>
    </section>
  )
}

// ------------------------------------------------------------------ list
function DeliveryList({
  deliveries,
  selectedId,
  onSelect,
  manage,
}: {
  deliveries: Delivery[]
  selectedId: number | null
  onSelect: (id: number) => void
  manage: boolean
}) {
  if (deliveries.length === 0) {
    return (
      <EmptyState
        title="No deliveries yet"
        description={manage
          ? 'Placed orders show up under Ready to ship. Set up their delivery there.'
          : 'Placed orders show up under Ready to ship. Owners, admins and logistics managers set up their delivery.'}
      />
    )
  }
  return (
    <ul className="delivery-list">
      {deliveries.map((d) => {
        const s = STATUS[d.tracking.status]
        const active = d.purchase_order_id === selectedId
        return (
          <li key={d.shipment_id}>
            <button
              className={`delivery-item ${active ? 'active' : ''}`}
              onClick={() => onSelect(d.purchase_order_id)}
              aria-pressed={active}
            >
              <span className="delivery-item-top">
                <span className="cell-mono">{d.po_number}</span>
                <Badge tone={s.tone}>{s.label}</Badge>
              </span>
              <span className="delivery-item-title">
                {d.component_name} · {formatNumber(d.quantity)} {d.unit}
              </span>
              <ScoreBar value={d.tracking.progress_pct} tone={s.tone} />
              <span className="delivery-item-meta">
                <span>
                  {d.driver?.name ??
                    (d.provider !== 'fleetbase'
                      ? 'Tracked by hand'
                      : d.tracking.status === 'ARRIVED'
                        ? 'Driver not recorded'
                        : 'No driver yet')}
                </span>
                <span>{etaText(d)}</span>
              </span>
            </button>
          </li>
        )
      })}
    </ul>
  )
}

// ------------------------------------------------------------------ detail + dispatch
function DeliveryDetail({
  delivery: d,
  drivers,
  status,
  onChanged,
  manage,
}: {
  delivery: Delivery
  drivers: FleetDriver[]
  status: FleetbaseStatus | null
  onChanged: () => Promise<void>
  manage: boolean
}) {
  const t = d.tracking
  const s = STATUS[t.status]
  const slack = slackText(t.slack_days)
  const onFleetbase = d.provider === 'fleetbase' && !!d.fleetbase_order_id
  const [busy, setBusy] = useState<string | null>(null)
  const [actionError, setActionError] = useState<string | null>(null)
  const [notice, setNotice] = useState<string | null>(null)
  const [driverId, setDriverId] = useState('')
  const [confirm, setConfirm] = useState<'complete' | 'fail' | null>(null)
  const [reason, setReason] = useState('not_home')
  const [outcome, setOutcome] = useState('try_later')

  const run = async (label: string, fn: () => Promise<unknown>, done: string) => {
    setBusy(label)
    setActionError(null)
    setNotice(null)
    try {
      await fn()
      setNotice(done)
      setConfirm(null)
      await onChanged()
    } catch (e: any) {
      setActionError(e.message)
    } finally {
      setBusy(null)
    }
  }

  const fbStatus = (d.fleetbase_status ?? '').toLowerCase()
  const canDispatch = manage && onFleetbase && t.status !== 'ARRIVED' && ['', 'created', 'pending', 'scheduled'].includes(fbStatus)
  const canFinish = manage && onFleetbase && t.status !== 'ARRIVED' && !['', 'created', 'pending', 'scheduled'].includes(fbStatus)

  return (
    <Card
      title={`${d.po_number} · ${d.component_name ?? ''}`}
      subtitle={`${formatNumber(d.quantity)} ${d.unit ?? ''} from ${d.supplier_name ?? 'supplier'}`}
      actions={<Badge tone={s.tone}>{s.label}</Badge>}
    >
      <div className="route-line">
        <div>
          <span className="route-label">Pickup</span>
          <span>{t.origin.name ?? `${t.origin.latitude}, ${t.origin.longitude}`}</span>
        </div>
        <span className="route-arrow" aria-hidden="true">→</span>
        <div>
          <span className="route-label">Dropoff</span>
          <span>{t.destination.name ?? `${t.destination.latitude}, ${t.destination.longitude}`}</span>
        </div>
      </div>

      <div className="progress-block">
        <ScoreBar value={t.progress_pct} tone={s.tone} />
        <div className="progress-meta">
          <span>
            {t.progress_pct.toFixed(0)}% · {t.remaining_distance_km.toFixed(1)} of {t.total_distance_km.toFixed(1)} km left
          </span>
          <span>{etaText(d)}</span>
        </div>
        {slack && t.status !== 'ARRIVED' && <p className={`tone-${slack.tone} slack`}>{slack.text}</p>}
      </div>

      <dl className="kv-grid compact">
        <div>
          <dt>Driver</dt>
          <dd>{d.driver?.name ?? '—'}</dd>
        </div>
        <div>
          <dt>Fleetbase order</dt>
          <dd className="cell-mono">{d.fleetbase_order_id ?? 'Not on Fleetbase'}</dd>
        </div>
        <div>
          <dt>Tracking no.</dt>
          <dd className="cell-mono">{d.tracking_number ?? '—'}</dd>
        </div>
        <div>
          <dt>Last update</dt>
          <dd>{t.current_position ? ago(t.current_position.recorded_at) : 'No position yet'}</dd>
        </div>
      </dl>

      {onFleetbase && (
        <div className="action-box">
          {canDispatch && (
            <div className="action-row">
              <label className="select-field">
                <span className="select-label">Driver</span>
                <select value={driverId} onChange={(e) => setDriverId(e.target.value)}>
                  <option value="">Choose a driver</option>
                  {drivers.map((drv) => (
                    <option key={drv.id} value={drv.id}>
                      {drv.name ?? drv.id}
                      {drv.online ? ' (online)' : ''}
                    </option>
                  ))}
                </select>
              </label>
              <button
                className="btn btn-primary"
                disabled={!driverId || !!busy}
                onClick={() => run('dispatch', () => api.dispatchDelivery(d.purchase_order_id, driverId), 'Dispatched.')}
              >
                {busy === 'dispatch' ? 'Dispatching...' : 'Assign & dispatch'}
              </button>
            </div>
          )}
          {canDispatch && drivers.length === 0 && (
            <p className="muted">No drivers yet. Add one under the Drivers tab.</p>
          )}

          {canFinish && confirm === null && (
            <div className="btn-row">
              <button className="btn btn-primary" onClick={() => setConfirm('complete')} disabled={!!busy}>
                Mark delivered
              </button>
              <button className="btn btn-secondary" onClick={() => setConfirm('fail')} disabled={!!busy}>
                Report failed attempt
              </button>
            </div>
          )}
          {confirm === 'complete' && (
            <div className="confirm-box">
              <p>
                Mark <strong>{d.po_number}</strong> as delivered? This completes the Fleetbase order and closes the
                purchase order as delivered.
              </p>
              <div className="btn-row">
                <button
                  className="btn btn-primary"
                  disabled={!!busy}
                  onClick={() => run('complete', () => api.completeDelivery(d.purchase_order_id), 'Marked delivered.')}
                >
                  {busy === 'complete' ? 'Saving...' : 'Confirm delivered'}
                </button>
                <button className="btn btn-secondary" onClick={() => setConfirm(null)} disabled={!!busy}>
                  Cancel
                </button>
              </div>
            </div>
          )}
          {confirm === 'fail' && status && (
            <div className="confirm-box">
              <div className="action-row">
                <label className="select-field">
                  <span className="select-label">What happened</span>
                  <select value={reason} onChange={(e) => setReason(e.target.value)}>
                    {Object.entries(status.fail_reasons).map(([k, v]) => (
                      <option key={k} value={k}>{v}</option>
                    ))}
                  </select>
                </label>
                <label className="select-field">
                  <span className="select-label">Next step</span>
                  <select value={outcome} onChange={(e) => setOutcome(e.target.value)}>
                    {Object.entries(status.fail_outcomes).map(([k, v]) => (
                      <option key={k} value={k}>{v}</option>
                    ))}
                  </select>
                </label>
              </div>
              <p className="muted">Records the attempt in Fleetbase and a one-day delay on this order's forecast.</p>
              <div className="btn-row">
                <button
                  className="btn btn-danger"
                  disabled={!!busy}
                  onClick={() =>
                    run('fail', () => api.failDelivery(d.purchase_order_id, reason, outcome), 'Failed attempt recorded.')
                  }
                >
                  {busy === 'fail' ? 'Saving...' : 'Record failed attempt'}
                </button>
                <button className="btn btn-secondary" onClick={() => setConfirm(null)} disabled={!!busy}>
                  Cancel
                </button>
              </div>
            </div>
          )}

          <div className="action-foot">
            <span className="muted">
              Fleetbase status: <strong>{d.fleetbase_status ?? 'unknown'}</strong> · synced {ago(d.synced_at)}
            </span>
            {manage && (
              <button
                className="btn btn-ghost btn-sm"
                disabled={!!busy}
                onClick={() => run('sync', () => api.syncDelivery(d.purchase_order_id), 'Synced.')}
              >
                {busy === 'sync' ? 'Syncing...' : 'Sync now'}
              </button>
            )}
          </div>
        </div>
      )}

      {notice && (
        <div className="callout callout-success" role="status">
          <span className="callout-icon"><CheckIcon /></span>
          <p className="callout-text">{notice}</p>
        </div>
      )}
      {actionError && <ErrorMessage message={actionError} />}
    </Card>
  )
}

// ------------------------------------------------------------------ drivers
function DriversPanel({
  configured,
  drivers,
  error,
  onFocus,
  onAdded,
  manage,
}: {
  configured: boolean
  drivers: FleetDriver[]
  error: string | null
  onFocus: (p: GeoPoint) => void
  onAdded: () => Promise<void>
  manage: boolean
}) {
  const [name, setName] = useState('')
  const [phone, setPhone] = useState('')
  const [saving, setSaving] = useState(false)
  const [addError, setAddError] = useState<string | null>(null)

  if (!configured) {
    return <EmptyState title="Fleetbase not connected" description="Drivers come from Fleetbase." />
  }

  const add = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!name.trim()) return
    setSaving(true)
    setAddError(null)
    try {
      await api.addDriver(name.trim(), phone.trim() || undefined)
      setName('')
      setPhone('')
      await onAdded()
    } catch (err: any) {
      setAddError(err.message)
    } finally {
      setSaving(false)
    }
  }

  return (
    <div className="drivers-panel">
      {error && <ErrorMessage message={error} />}
      {drivers.length === 0 ? (
        <EmptyState
          title="No drivers yet"
          description={manage
            ? "Add one below. They can sign in to Fleetbase's driver app later."
            : 'Owners, admins and logistics managers can add drivers.'}
        />
      ) : (
        <ul className="driver-list">
          {drivers.map((drv) => (
            <li key={drv.id}>
              <button
                className="driver-item"
                onClick={() => drv.location && onFocus(drv.location)}
                disabled={!drv.location}
                title={drv.location ? 'Show on map' : 'No position yet'}
              >
                <span className={`presence ${drv.online ? 'on' : ''}`} aria-label={drv.online ? 'Online' : 'Offline'} />
                <span className="driver-main">
                  <span className="driver-name">{drv.name ?? drv.id}</span>
                  <span className="muted">
                    {drv.current_order ? `On ${drv.current_order}` : drv.status ?? (drv.online ? 'Available' : 'Offline')}
                    {drv.vehicle_name ? ` · ${drv.vehicle_name}` : ''}
                  </span>
                </span>
                <span className="muted">{drv.location ? 'On map' : 'No GPS'}</span>
              </button>
            </li>
          ))}
        </ul>
      )}
      {manage && <form className="add-driver" onSubmit={add}>
        <span className="select-label">Add a driver</span>
        <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Name" aria-label="Driver name" />
        <input
          value={phone}
          onChange={(e) => setPhone(e.target.value)}
          placeholder="Phone (optional)"
          aria-label="Driver phone"
        />
        <button className="btn btn-secondary" type="submit" disabled={!name.trim() || saving}>
          {saving ? 'Adding...' : 'Add driver'}
        </button>
        {addError && <ErrorMessage message={addError} />}
      </form>}
    </div>
  )
}

// ------------------------------------------------------------------ ready to ship
function ReadyToShip({
  pos,
  active,
  onStart,
  manage,
}: {
  pos: PoBrief[]
  active: PoBrief | null
  onStart: (po: PoBrief) => void
  manage: boolean
}) {
  if (pos.length === 0) {
    return <EmptyState title="Nothing waiting" description="Every placed order already has a delivery." />
  }
  const body = (po: PoBrief) => (
    <>
      <span className="delivery-item-top">
        <span className="cell-mono">{po.po_number}</span>
        <Badge tone="info">{manage ? 'Set up delivery' : 'No delivery yet'}</Badge>
      </span>
      <span className="delivery-item-title">
        {po.component_name} · {formatNumber(po.quantity)} {po.unit}
      </span>
      <span className="delivery-item-meta">
        <span>{po.supplier_name}</span>
        <span>Needed {formatDate(po.required_by)}</span>
      </span>
    </>
  )
  return (
    <>
      {!manage && <p className="muted">Owners, admins and logistics managers set up deliveries for these orders.</p>}
      <ul className="delivery-list">
        {pos.map((po) => (
          <li key={po.purchase_order_id}>
            {manage ? (
              <button
                className={`delivery-item ${active?.purchase_order_id === po.purchase_order_id ? 'active' : ''}`}
                onClick={() => onStart(po)}
              >
                {body(po)}
              </button>
            ) : (
              <div className="delivery-item">{body(po)}</div>
            )}
          </li>
        ))}
      </ul>
    </>
  )
}

interface PointFields {
  name: string
  latitude: string
  longitude: string
}

function toPoint(f: PointFields): GeoPoint | null {
  const lat = Number(f.latitude)
  const lng = Number(f.longitude)
  if (f.latitude === '' || f.longitude === '' || Number.isNaN(lat) || Number.isNaN(lng)) return null
  if (lat < -90 || lat > 90 || lng < -180 || lng > 180) return null
  return { latitude: lat, longitude: lng }
}

function ShipForm({
  po,
  fleetbaseReady,
  pickMode,
  setPickMode,
  onDraft,
  registerPick,
  onCancel,
  onDone,
}: {
  po: PoBrief
  fleetbaseReady: boolean
  pickMode: 'origin' | 'destination' | null
  setPickMode: (m: 'origin' | 'destination' | null) => void
  onDraft: (d: { origin: GeoPoint | null; destination: GeoPoint | null }) => void
  registerPick: (fn: (p: GeoPoint) => void) => void
  onCancel: () => void
  onDone: (poId: number) => Promise<void>
}) {
  const [origin, setOrigin] = useState<PointFields>(() => ({
    name: [po.supplier_name, po.supplier_location].filter(Boolean).join(', '),
    latitude: po.supplier_latitude?.toString() ?? '',
    longitude: po.supplier_longitude?.toString() ?? '',
  }))
  const [destination, setDestination] = useState<PointFields>(
    () => readWarehouse() ?? { name: '', latitude: '', longitude: '' },
  )
  const [sendToFleetbase, setSendToFleetbase] = useState(fleetbaseReady)
  const [saving, setSaving] = useState(false)
  const [formError, setFormError] = useState<string | null>(null)

  const o = toPoint(origin)
  const dst = toPoint(destination)

  useEffect(() => {
    onDraft({ origin: o, destination: dst })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [origin.latitude, origin.longitude, destination.latitude, destination.longitude])

  useEffect(() => {
    registerPick((p) => {
      const coords = { latitude: String(p.latitude), longitude: String(p.longitude) }
      if (pickMode === 'origin') setOrigin((prev) => ({ ...prev, ...coords }))
      if (pickMode === 'destination') setDestination((prev) => ({ ...prev, ...coords }))
      setPickMode(null)
    })
  }, [pickMode, registerPick, setPickMode])

  const submit = async (e: React.FormEvent) => {
    e.preventDefault()
    if (!o || !dst) return
    setSaving(true)
    setFormError(null)
    try {
      await api.registerShipment(po.purchase_order_id, {
        mode: 'ROAD',
        origin_name: origin.name || undefined,
        origin_latitude: o.latitude,
        origin_longitude: o.longitude,
        destination_name: destination.name || undefined,
        destination_latitude: dst.latitude,
        destination_longitude: dst.longitude,
      })
      saveWarehouse(destination)
      if (sendToFleetbase) await api.sendToFleetbase(po.purchase_order_id)
      await onDone(po.purchase_order_id)
    } catch (err: any) {
      setFormError(err.message)
    } finally {
      setSaving(false)
    }
  }

  const pointFields = (label: string, mode: 'origin' | 'destination', value: PointFields,
    set: (v: PointFields) => void) => (
    <fieldset className="point-fields">
      <legend>{label}</legend>
      <input
        value={value.name}
        onChange={(e) => set({ ...value, name: e.target.value })}
        placeholder="Name or address"
        aria-label={`${label} name`}
      />
      <div className="coord-row">
        <input
          value={value.latitude}
          onChange={(e) => set({ ...value, latitude: e.target.value })}
          placeholder="Latitude"
          inputMode="decimal"
          aria-label={`${label} latitude`}
        />
        <input
          value={value.longitude}
          onChange={(e) => set({ ...value, longitude: e.target.value })}
          placeholder="Longitude"
          inputMode="decimal"
          aria-label={`${label} longitude`}
        />
        <button
          type="button"
          className={`btn btn-sm ${pickMode === mode ? 'btn-primary' : 'btn-secondary'}`}
          onClick={() => setPickMode(pickMode === mode ? null : mode)}
        >
          {pickMode === mode ? 'Click the map...' : 'Pick on map'}
        </button>
      </div>
    </fieldset>
  )

  return (
    <Card
      title={`Set up delivery for ${po.po_number}`}
      subtitle={`${po.component_name ?? ''} · ${formatNumber(po.quantity)} ${po.unit ?? ''} from ${po.supplier_name ?? 'supplier'}`}
    >
      <form className="ship-form" onSubmit={submit}>
        {pointFields('Pickup', 'origin', origin, setOrigin)}
        {pointFields('Dropoff', 'destination', destination, setDestination)}
        {fleetbaseReady && (
          <label className="check-row">
            <input type="checkbox" checked={sendToFleetbase} onChange={(e) => setSendToFleetbase(e.target.checked)} />
            Create the delivery in Fleetbase so a driver can be dispatched
          </label>
        )}
        <div className="btn-row">
          <button className="btn btn-primary" type="submit" disabled={!o || !dst || saving}>
            {saving ? 'Saving...' : sendToFleetbase ? 'Create delivery' : 'Start tracking'}
          </button>
          <button className="btn btn-secondary" type="button" onClick={onCancel} disabled={saving}>
            Cancel
          </button>
        </div>
        {(!o || !dst) && <p className="muted">Enter coordinates or pick both points on the map.</p>}
        {formError && <ErrorMessage message={formError} />}
      </form>
    </Card>
  )
}
