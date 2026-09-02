import { useState, useEffect } from 'react'
import { api } from '../api/client'
import type { PurchaseOrder, InventoryRiskResponse } from '../api/types'
import { LoadingSpinner } from './LoadingSpinner'
import { ErrorMessage } from './ErrorMessage'

export function InventoryRisk() {
  const [orders, setOrders] = useState<PurchaseOrder[]>([])
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [risk, setRisk] = useState<InventoryRiskResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  useEffect(() => {
    api.getPurchaseOrders().then(setOrders).catch(() => {})
  }, [])

  useEffect(() => {
    if (!selectedId) return
    setLoading(true)
    setError(null)
    setRisk(null)
    api.getInventoryRisk(selectedId)
      .then(setRisk)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false))
  }, [selectedId])

  return (
    <section data-testid="inventory-risk-section">
      <h2>Inventory Risk</h2>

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
                {po.po_number}
              </option>
            ))}
          </select>
        </label>
      </div>

      {loading && <LoadingSpinner />}
      {error && <ErrorMessage message={error} />}

      {risk && (
        <div className="risk-card" data-testid="risk-result">
          <div className="risk-header">
            <h3>
              {risk.component_name} — {risk.po_number}
            </h3>
            {risk.is_critical && <span className="critical-badge">CRITICAL</span>}
          </div>

          <div className="risk-grid">
            <div className="metric">
              <span className="metric-label">Available Stock</span>
              <span className="metric-value">{risk.available_stock}</span>
            </div>
            <div className="metric">
              <span className="metric-label">Projected at Arrival</span>
              <span
                className="metric-value"
                style={{ color: risk.projected_stock_at_arrival < 0 ? '#ef4444' : '#10b981' }}
              >
                {risk.projected_stock_at_arrival}
              </span>
            </div>
            <div className="metric">
              <span className="metric-label">Days Until Stockout</span>
              <span className="metric-value">{risk.days_until_stockout}</span>
            </div>
            <div className="metric">
              <span className="metric-label">Days Until Arrival</span>
              <span className="metric-value">{risk.days_until_arrival}</span>
            </div>
            <div className="metric">
              <span className="metric-label">Stockout Risk</span>
              <span className="metric-value" style={{ color: risk.stockout_risk ? '#ef4444' : '#10b981' }}>
                {risk.stockout_risk ? 'YES' : 'NO'}
              </span>
            </div>
            <div className="metric">
              <span className="metric-label">Safety Stock Violation</span>
              <span className="metric-value" style={{ color: risk.safety_stock_violation ? '#ef4444' : '#10b981' }}>
                {risk.safety_stock_violation ? 'YES' : 'NO'}
              </span>
            </div>
            <div className="metric">
              <span className="metric-label">Production Units at Risk</span>
              <span className="metric-value" style={{ color: risk.production_units_at_risk > 0 ? '#ef4444' : '#10b981' }}>
                {risk.production_units_at_risk}
              </span>
            </div>
          </div>

          <div className="risk-summary">
            <strong>Risk Summary:</strong> {risk.risk_summary}
          </div>

          <div className="inventory-profile">
            <h4>Inventory Profile</h4>
            <div className="profile-grid">
              <div>Current Stock: {risk.inventory_profile.current_stock}</div>
              <div>Reserved: {risk.inventory_profile.reserved_stock}</div>
              <div>Safety Stock: {risk.inventory_profile.safety_stock}</div>
              <div>Daily Consumption: {risk.inventory_profile.daily_consumption}</div>
            </div>
          </div>
        </div>
      )}

      {!loading && selectedId && !risk && !error && (
        <p className="empty-state">No risk data available for this order.</p>
      )}
    </section>
  )
}
