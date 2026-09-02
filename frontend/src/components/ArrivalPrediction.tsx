import { useState, useEffect } from 'react'
import { api } from '../api/client'
import type { PurchaseOrder, PredictionResponse, PredictionHistoryEntry } from '../api/types'
import { LoadingSpinner } from './LoadingSpinner'
import { ErrorMessage } from './ErrorMessage'

const RISK_COLORS: Record<string, string> = {
  low: '#10b981',
  medium: '#f59e0b',
  high: '#ef4444',
}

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
      events.push({ day, type: 'SUPPLIER_DELAY', description: 'Customs delay — 3 day hold' })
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

    states.push({
      day,
      events,
      prediction: {
        ...base,
        predicted_days_remaining: adjustedDays,
        delay_probability: adjustedDelay,
        risk_level: riskLevel,
        is_predicted_late: adjustedDays < 0,
      },
    })
  }
  return states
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
    api.getPurchaseOrders().then(setOrders).catch(() => {})
  }, [])

  useEffect(() => {
    if (!selectedId) return
    setLoading(true)
    setError(null)
    setPrediction(null)
    setHistory([])
    setSimMode(false)
    setSimStates([])
    Promise.all([
      api.getPrediction(selectedId),
      api.getPredictionHistory(selectedId).catch(() => [] as PredictionHistoryEntry[]),
    ])
      .then(([pred, hist]) => {
        setPrediction(pred)
        setHistory(hist)
        // Pre-compute simulation timeline
        const states = simulateTimeline(pred, simTotalDays)
        setSimStates(states)
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false))
  }, [selectedId, simTotalDays])

  const currentSim = simMode && simStates.length > 0 ? simStates[simDay] : null
  const displayPrediction = currentSim ? currentSim.prediction : prediction

  return (
    <section data-testid="arrival-prediction-section">
      <h2>Arrival Prediction</h2>

      <div className="controls">
        <label>
          Select Purchase Order:
          <select
            value={selectedId ?? ''}
            onChange={(e) => setSelectedId(Number(e.target.value) || null)}
          >
            <option value="">-- choose --</option>
            {orders.map((po) => (
              <option key={po.id} value={po.id}>
                {po.po_number} ({po.status})
              </option>
            ))}
          </select>
        </label>
      </div>

      {loading && <LoadingSpinner />}
      {error && <ErrorMessage message={error} />}

      {prediction && (
        <>
          {/* Time Simulation Controls */}
          <div className="sim-controls">
            <label className="sim-toggle">
              <input
                type="checkbox"
                checked={simMode}
                onChange={(e) => {
                  setSimMode(e.target.checked)
                  setSimDay(0)
                }}
              />
              Time Simulation Mode
            </label>
            {simMode && (
              <div className="sim-slider">
                <label>
                  Total timeline:
                  <select
                    value={simTotalDays}
                    onChange={(e) => setSimTotalDays(Number(e.target.value))}
                  >
                    <option value={14}>14 days</option>
                    <option value={30}>30 days</option>
                    <option value={60}>60 days</option>
                  </select>
                </label>
                <label>
                  Day {simDay} / {simTotalDays}
                  <input
                    type="range"
                    min={0}
                    max={simTotalDays}
                    value={simDay}
                    onChange={(e) => setSimDay(Number(e.target.value))}
                  />
                </label>
                {currentSim && currentSim.events.length > 0 && (
                  <div className="sim-events">
                    {currentSim.events.map((ev, i) => (
                      <span key={i} className={`sim-event sim-event-${ev.type.toLowerCase().includes('delay') ? 'bad' : 'good'}`}>
                        Day {ev.day}: {ev.description}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            )}
          </div>

          {/* Prediction Card */}
          {displayPrediction && (
            <div className="prediction-card" data-testid="prediction-result">
              <div className="prediction-grid">
                <div className="metric">
                  <span className="metric-label">Predicted Arrival</span>
                  <span className="metric-value">
                    {new Date(displayPrediction.predicted_arrival_date).toLocaleDateString()}
                  </span>
                </div>
                <div className="metric">
                  <span className="metric-label">Days Remaining</span>
                  <span className="metric-value">{displayPrediction.predicted_days_remaining}</span>
                </div>
                <div className="metric">
                  <span className="metric-label">Delay Probability</span>
                  <span className="metric-value">
                    {(displayPrediction.delay_probability * 100).toFixed(1)}%
                  </span>
                </div>
                <div className="metric">
                  <span className="metric-label">Risk Level</span>
                  <span
                    className="metric-value risk-badge"
                    style={{ color: RISK_COLORS[displayPrediction.risk_level] || '#6b7280' }}
                  >
                    {displayPrediction.risk_level.toUpperCase()}
                  </span>
                </div>
                <div className="metric">
                  <span className="metric-label">Predicted Late</span>
                  <span className="metric-value">
                    {displayPrediction.is_predicted_late ? 'Yes' : 'No'}
                  </span>
                </div>
              </div>
            </div>
          )}

          {/* Timeline visualization */}
          {simMode && simStates.length > 0 && (
            <div className="timeline-bar">
              <div className="timeline-track">
                {simStates.map((s, i) => {
                  const color = s.prediction.risk_level === 'high' ? '#ef4444'
                    : s.prediction.risk_level === 'medium' ? '#f59e0b' : '#10b981'
                  return (
                    <div
                      key={i}
                      className="timeline-segment"
                      style={{
                        background: i <= simDay ? color : '#e2e8f0',
                        width: `${100 / simStates.length}%`,
                      }}
                      title={`Day ${i}: ${s.prediction.risk_level} risk`}
                    />
                  )
                })}
              </div>
              <div className="timeline-legend">
                <span className="legend-item"><span className="legend-dot" style={{ background: '#10b981' }} /> Low Risk</span>
                <span className="legend-item"><span className="legend-dot" style={{ background: '#f59e0b' }} /> Medium Risk</span>
                <span className="legend-item"><span className="legend-dot" style={{ background: '#ef4444' }} /> High Risk</span>
              </div>
            </div>
          )}
        </>
      )}

      {/* Prediction History */}
      {history.length > 0 && !simMode && (
        <div className="prediction-history">
          <h3>Prediction History</h3>
          <table className="data-table">
            <thead>
              <tr>
                <th>Date</th>
                <th>Predicted Arrival</th>
                <th>Days Remaining</th>
                <th>Delay Prob</th>
                <th>Risk</th>
                <th>Trigger</th>
              </tr>
            </thead>
            <tbody>
              {history.map((h) => (
                <tr key={h.id}>
                  <td>{new Date(h.created_at).toLocaleString()}</td>
                  <td>{new Date(h.predicted_arrival_date).toLocaleDateString()}</td>
                  <td>{h.predicted_days_remaining}</td>
                  <td>{(h.delay_probability * 100).toFixed(1)}%</td>
                  <td>
                    <span
                      className="risk-badge"
                      style={{ color: RISK_COLORS[h.risk_level] || '#6b7280' }}
                    >
                      {h.risk_level}
                    </span>
                  </td>
                  <td>{h.triggering_event_id ? `Event #${h.triggering_event_id}` : 'Initial'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {!loading && selectedId && !prediction && !error && (
        <p className="empty-state">No prediction available for this order.</p>
      )}
    </section>
  )
}
