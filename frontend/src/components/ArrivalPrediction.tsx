import { useState, useEffect } from 'react'
import { api } from '../api/client'
import type { PurchaseOrder, PredictionResponse, PredictionHistoryEntry } from '../api/types'
import { LoadingSpinner } from './LoadingSpinner'
import { ErrorMessage } from './ErrorMessage'
import { Badge, Card, EmptyState, PageHeader, SelectField, Stat, formatDate, type Tone } from './ui'
import { statusLabel } from './PurchaseOrdersSection'

const RISK_TONES: Record<string, Tone> = { low: 'success', medium: 'warning', high: 'danger' }

function riskLabel(level: string): string {
  return `${level.charAt(0).toUpperCase()}${level.slice(1)} risk`
}

const DAY_MS = 24 * 60 * 60 * 1000

interface SimState {
  day: number
  events: Array<{ day: number; type: string; description: string }>
  prediction: PredictionResponse
}

function simulateTimeline(base: PredictionResponse, totalDays: number): SimState[] {
  const states: SimState[] = []
  const baseDays = base.predicted_days_remaining
  const baseDelay = base.delay_probability

  for (let day = 0; day <= totalDays; day++) {
    const progress = day / Math.max(totalDays, 1)
    const events: SimState['events'] = []

    // Simulate events at specific days
    if (day === Math.floor(totalDays * 0.15)) {
      events.push({ day, type: 'PRODUCTION_PROGRESS_UPDATED', description: 'Production 25% complete' })
    }
    if (day === Math.floor(totalDays * 0.35)) {
      events.push({ day, type: 'SHIPMENT_DISPATCHED', description: 'Shipment dispatched from factory' })
    }
    if (day === Math.floor(totalDays * 0.55)) {
      events.push({ day, type: 'SUPPLIER_DELAY', description: 'Customs delay, 3 day hold' })
    }
    if (day === Math.floor(totalDays * 0.75)) {
      events.push({ day, type: 'TRANSIT_DELAY', description: 'Weather disruption in transit' })
    }
    if (day === Math.floor(totalDays * 0.9)) {
      events.push({ day, type: 'WAREHOUSE_DELAY', description: 'Unloading backlog at warehouse' })
    }

    // Calculate adjusted prediction
    let delayBoost = 0
    let riskBoost = 0
    for (const s of states) {
      for (const e of s.events) {
        if (e.type === 'SUPPLIER_DELAY') { delayBoost += 3; riskBoost += 0.15 }
        if (e.type === 'TRANSIT_DELAY') { delayBoost += 2; riskBoost += 0.10 }
        if (e.type === 'WAREHOUSE_DELAY') { delayBoost += 1; riskBoost += 0.05 }
        if (e.type === 'SHIPMENT_DISPATCHED') { delayBoost -= 1; riskBoost -= 0.05 }
        if (e.type === 'PRODUCTION_PROGRESS_UPDATED') { riskBoost -= 0.08 }
      }
    }

    const adjustedDays = Math.max(1, baseDays - day + delayBoost)
    const adjustedDelay = Math.min(1, Math.max(0, baseDelay + riskBoost + progress * 0.1))
    let riskLevel = 'low'
    if (adjustedDelay > 0.7) riskLevel = 'high'
    else if (adjustedDelay > 0.3) riskLevel = 'medium'

    // Shift the arrival date by however far the simulated events moved it
    const shiftDays = adjustedDays + day - baseDays
    const arrival = new Date(new Date(base.predicted_arrival_date).getTime() + shiftDays * DAY_MS)

    states.push({
      day,
      events,
      prediction: {
        ...base,
        predicted_arrival_date: Number.isNaN(arrival.getTime()) ? base.predicted_arrival_date : arrival.toISOString(),
        predicted_days_remaining: adjustedDays,
        delay_probability: adjustedDelay,
        risk_level: riskLevel,
        is_predicted_late: adjustedDays < 0,
      },
    })
  }
  return states
}

/** Days between predicted arrival and the date stock is needed (positive = early). */
function slackDays(p: PredictionResponse): number | null {
  if (!p.required_inventory_date) return null
  const need = new Date(p.required_inventory_date).getTime()
  const arrive = new Date(p.predicted_arrival_date).getTime()
  if (Number.isNaN(need) || Number.isNaN(arrive)) return null
  return Math.round((need - arrive) / DAY_MS)
}

export function ArrivalPrediction() {
  const [orders, setOrders] = useState<PurchaseOrder[]>([])
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [prediction, setPrediction] = useState<PredictionResponse | null>(null)
  const [history, setHistory] = useState<PredictionHistoryEntry[]>([])
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Simulation state
  const [simMode, setSimMode] = useState(false)
  const [simDay, setSimDay] = useState(0)
  const [simStates, setSimStates] = useState<SimState[]>([])
  const [simTotalDays, setSimTotalDays] = useState(30)

  useEffect(() => {
    api.getPurchaseOrders()
      .then((list) => {
        setOrders(list)
        if (list.length > 0) setSelectedId((current) => current ?? list[0].id)
      })
      .catch((e) => setError(e.message))
  }, [])

  const selectedOrder = orders.find((o) => o.id === selectedId)
  const closed = selectedOrder?.status === 'DELIVERED' || selectedOrder?.status === 'CANCELLED'

  useEffect(() => {
    if (!selectedId) return
    setLoading(true)
    setError(null)
    setPrediction(null)
    setHistory([])
    setSimStates([])
    if (closed) {
      // Nothing left to predict; show how the forecast evolved instead
      api.getPredictionHistory(selectedId)
        .then(setHistory)
        .catch(() => setHistory([]))
        .finally(() => setLoading(false))
      return
    }
    Promise.all([
      api.getPrediction(selectedId),
      api.getPredictionHistory(selectedId).catch(() => [] as PredictionHistoryEntry[]),
    ])
      .then(([pred, hist]) => {
        setPrediction(pred)
        setHistory(hist)
        setSimStates(simulateTimeline(pred, simTotalDays))
        setSimDay(0)
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false))
  }, [selectedId, simTotalDays, closed])

  const currentSim = simMode && simStates.length > 0 ? simStates[Math.min(simDay, simStates.length - 1)] : null
  const shown = currentSim ? currentSim.prediction : prediction
  const slack = shown ? slackDays(shown) : null
  const pastEvents = simMode ? simStates.slice(0, simDay + 1).flatMap((s) => s.events) : []

  return (
    <section data-testid="arrival-prediction-section">
      <PageHeader
        title="Arrival Prediction"
        description="When each order is likely to land, and how likely it is to slip."
        actions={
          orders.length > 0 ? (
            <SelectField
              label="Purchase order"
              value={selectedId}
              onChange={setSelectedId}
              placeholder="Choose an order"
              options={orders.map((po) => ({ value: po.id, label: `${po.po_number} · ${statusLabel(po.status)}` }))}
            />
          ) : undefined
        }
      />

      {error && <ErrorMessage message={error} />}
      {loading && <LoadingSpinner label="Predicting arrival..." />}

      {!loading && !error && orders.length === 0 && (
        <Card>
          <EmptyState
            title="No orders to predict"
            description="Place an order from Supplier Intelligence and its arrival forecast shows up here."
          />
        </Card>
      )}

      {!loading && closed && selectedOrder && (
        <Card className="hero-card">
          <div className="hero">
            <div>
              <p className="hero-kicker">{selectedOrder.status === 'DELIVERED' ? 'Delivered' : 'Cancelled'}</p>
              <p className="hero-value">
                {selectedOrder.status === 'DELIVERED'
                  ? formatDate(selectedOrder.updated_at ?? selectedOrder.created_at)
                  : 'No delivery'}
              </p>
              <p className="hero-sub">
                {selectedOrder.status === 'DELIVERED'
                  ? `Needed by ${formatDate(selectedOrder.required_inventory_date)}. Nothing left to predict.`
                  : 'This order was cancelled, so there is no arrival to predict.'}
              </p>
            </div>
            <Badge tone={selectedOrder.status === 'DELIVERED' ? 'success' : 'danger'}>
              {statusLabel(selectedOrder.status)}
            </Badge>
          </div>
        </Card>
      )}

      {!loading && closed && history.length > 0 && (
        <Card title="Forecast history" subtitle="How the prediction changed while the order was on its way." flush>
          <div className="table-scroll">
            <table className="data-table">
              <thead>
                <tr>
                  <th>Recorded</th>
                  <th>Predicted arrival</th>
                  <th className="num">Delay prob.</th>
                  <th>Risk</th>
                  <th>Trigger</th>
                </tr>
              </thead>
              <tbody>
                {history.map((h) => (
                  <tr key={h.id}>
                    <td className="cell-muted">{new Date(h.created_at).toLocaleString()}</td>
                    <td>{formatDate(h.predicted_arrival_date)}</td>
                    <td className="num">{(h.delay_probability * 100).toFixed(1)}%</td>
                    <td><Badge tone={RISK_TONES[h.risk_level] ?? 'neutral'}>{riskLabel(h.risk_level)}</Badge></td>
                    <td className="cell-muted">{h.triggering_event_id ? `Event #${h.triggering_event_id}` : 'Initial'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Card>
      )}

      {!loading && shown && (
        <>
          <Card className="hero-card">
            <div className="hero">
              <div>
                <p className="hero-kicker">
                  {currentSim ? `Simulated, day ${currentSim.day} of ${simTotalDays}` : 'Expected arrival'}
                </p>
                <p className="hero-value">{formatDate(shown.predicted_arrival_date)}</p>
                <p className="hero-sub">
                  {slack === null
                    ? 'No need-by date on this order.'
                    : slack >= 0
                      ? `${slack} day${slack === 1 ? '' : 's'} before it's needed (${formatDate(shown.required_inventory_date)}).`
                      : `${-slack} day${slack === -1 ? '' : 's'} after it's needed (${formatDate(shown.required_inventory_date)}).`}
                </p>
              </div>
              <Badge tone={RISK_TONES[shown.risk_level] ?? 'neutral'}>{riskLabel(shown.risk_level)}</Badge>
            </div>
          </Card>

          <div className="stat-grid">
            <Stat label="Days remaining" value={shown.predicted_days_remaining} />
            <Stat
              label="Delay probability"
              value={`${(shown.delay_probability * 100).toFixed(1)}%`}
              tone={RISK_TONES[shown.risk_level]}
            />
            <Stat
              label="Risk level"
              value={shown.risk_level.toUpperCase()}
              tone={RISK_TONES[shown.risk_level]}
            />
            <Stat
              label="On time?"
              value={shown.is_predicted_late || (slack !== null && slack < 0) ? 'Late' : 'On time'}
              tone={shown.is_predicted_late || (slack !== null && slack < 0) ? 'danger' : 'success'}
            />
          </div>

          <Card
            title="What-if simulation"
            subtitle="Step through a typical shipment with sample delays to see how the forecast moves."
            actions={
              <label className="switch">
                <input
                  type="checkbox"
                  checked={simMode}
                  onChange={(e) => {
                    setSimMode(e.target.checked)
                    setSimDay(0)
                  }}
                />
                <span className="switch-track" aria-hidden="true" />
                <span>Simulate</span>
              </label>
            }
          >
            {simMode ? (
              <div className="sim">
                <div className="sim-controls">
                  <label className="select-field compact">
                    <span className="select-label">Timeline</span>
                    <select value={simTotalDays} onChange={(e) => setSimTotalDays(Number(e.target.value))}>
                      <option value={14}>14 days</option>
                      <option value={30}>30 days</option>
                      <option value={60}>60 days</option>
                    </select>
                  </label>
                  <label className="range-field">
                    <span className="select-label">Day {simDay} of {simTotalDays}</span>
                    <input
                      type="range"
                      min={0}
                      max={simTotalDays}
                      value={simDay}
                      onChange={(e) => setSimDay(Number(e.target.value))}
                    />
                  </label>
                </div>

                <div className="timeline" aria-hidden="true">
                  {simStates.map((s, i) => (
                    <span
                      key={i}
                      className={`timeline-seg ${i <= simDay ? `fill-${RISK_TONES[s.prediction.risk_level]}` : ''}`}
                      title={`Day ${i}: ${s.prediction.risk_level} risk`}
                    />
                  ))}
                </div>
                <div className="legend">
                  <span><i className="dot fill-success" /> Low</span>
                  <span><i className="dot fill-warning" /> Medium</span>
                  <span><i className="dot fill-danger" /> High</span>
                </div>

                {pastEvents.length > 0 ? (
                  <ol className="event-list">
                    {pastEvents.map((ev) => (
                      <li key={`${ev.day}-${ev.type}`} className={ev.type.includes('DELAY') ? 'bad' : 'good'}>
                        <span className="event-day">Day {ev.day}</span>
                        {ev.description}
                      </li>
                    ))}
                  </ol>
                ) : (
                  <p className="muted">Move the slider to play out shipment events.</p>
                )}
              </div>
            ) : (
              <p className="muted">Off. Showing the model's current forecast.</p>
            )}
          </Card>

          {history.length > 0 && !simMode && (
            <Card title="Forecast history" subtitle="How the prediction changed as events came in." flush>
              <div className="table-scroll">
                <table className="data-table">
                  <thead>
                    <tr>
                      <th>Recorded</th>
                      <th>Predicted arrival</th>
                      <th className="num">Days left</th>
                      <th className="num">Delay prob.</th>
                      <th>Risk</th>
                      <th>Trigger</th>
                    </tr>
                  </thead>
                  <tbody>
                    {history.map((h) => (
                      <tr key={h.id}>
                        <td className="cell-muted">{new Date(h.created_at).toLocaleString()}</td>
                        <td>{formatDate(h.predicted_arrival_date)}</td>
                        <td className="num">{h.predicted_days_remaining}</td>
                        <td className="num">{(h.delay_probability * 100).toFixed(1)}%</td>
                        <td><Badge tone={RISK_TONES[h.risk_level] ?? 'neutral'}>{riskLabel(h.risk_level)}</Badge></td>
                        <td className="cell-muted">{h.triggering_event_id ? `Event #${h.triggering_event_id}` : 'Initial'}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </Card>
          )}
        </>
      )}

      {!loading && selectedId && !closed && !prediction && !error && (
        <Card><EmptyState title="No prediction for this order" /></Card>
      )}
    </section>
  )
}
