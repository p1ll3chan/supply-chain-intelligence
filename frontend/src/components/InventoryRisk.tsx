import { useState, useEffect } from 'react'
import { api } from '../api/client'
import type { PurchaseOrder, InventoryRiskResponse } from '../api/types'
import { LoadingSpinner } from './LoadingSpinner'
import { ErrorMessage } from './ErrorMessage'
import { Badge, Card, EmptyState, PageHeader, SelectField, Stat, formatNumber, type Tone } from './ui'
import { AlertIcon, CheckIcon } from './icons'
import { StockLevelsCard } from './StockLevels'
import { ApiError } from '../api/client'

function overall(risk: InventoryRiskResponse): { tone: Tone; label: string } {
  if (risk.is_critical) return { tone: 'danger', label: 'Critical' }
  if (risk.stockout_risk || risk.safety_stock_violation) return { tone: 'warning', label: 'At risk' }
  return { tone: 'success', label: 'Healthy' }
}

/** Stock runway vs delivery: does stock run out before the order arrives? */
function Runway({ risk }: { risk: InventoryRiskResponse }) {
  const stockout = Math.max(0, risk.days_until_stockout)
  const arrival = Math.max(0, risk.days_until_arrival)
  const span = Math.max(stockout, arrival, 1) * 1.1
  const gap = arrival - stockout
  const short = gap > 0

  return (
    <div className="runway">
      <div className="runway-track">
        <span
          className={`runway-fill ${short ? 'fill-danger' : 'fill-success'}`}
          style={{ width: `${(stockout / span) * 100}%` }}
        />
        <span className="runway-marker" style={{ left: `${(arrival / span) * 100}%` }}>
          <span className="runway-marker-label">Delivery, day {risk.days_until_arrival}</span>
        </span>
      </div>
      <div className="runway-scale">
        <span>Today</span>
        <span
          className="runway-stockout"
          style={{ left: `${Math.min(85, Math.max(15, (stockout / span) * 100))}%` }}
        >
          Stock lasts {risk.days_until_stockout} days
        </span>
      </div>
      <p className={`runway-verdict tone-${short ? 'danger' : 'success'}`}>
        {short
          ? `Stock runs out ${gap} day${gap === 1 ? '' : 's'} before the delivery arrives.`
          : `Delivery lands with ${-gap} day${gap === -1 ? '' : 's'} of stock to spare.`}
      </p>
    </div>
  )
}

export function InventoryRisk() {
  const [orders, setOrders] = useState<PurchaseOrder[]>([])
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [risk, setRisk] = useState<InventoryRiskResponse | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const [noStock, setNoStock] = useState(false)
  const [reload, setReload] = useState(0)

  useEffect(() => {
    api.getPurchaseOrders()
      .then((list) => {
        setOrders(list)
        if (list.length > 0) setSelectedId((current) => current ?? list[0].id)
      })
      .catch((e) => setError(e.message))
  }, [])

  useEffect(() => {
    if (!selectedId) return
    setLoading(true)
    setError(null)
    setRisk(null)
    setNoStock(false)
    api.getInventoryRisk(selectedId)
      .then(setRisk)
      // No stock levels yet: not an error, the card below asks for them
      .catch((e) => (e instanceof ApiError && e.status === 404 && /inventory profile/i.test(e.message)
        ? setNoStock(true) : setError(e.message)))
      .finally(() => setLoading(false))
  }, [selectedId, reload])
  const selected = orders.find((po) => po.id === selectedId)

  const status = risk ? overall(risk) : null
  const profile = risk?.inventory_profile

  return (
    <section data-testid="inventory-risk-section">
      <PageHeader
        title="Inventory Risk"
        description="Whether you will run short before an order arrives, and how much production is exposed."
        actions={
          orders.length > 0 ? (
            <SelectField
              label="Purchase order"
              value={selectedId}
              onChange={setSelectedId}
              placeholder="Choose an order"
              options={orders.map((po) => ({ value: po.id, label: po.po_number }))}
            />
          ) : undefined
        }
      />

      {error && <ErrorMessage message={error} />}
      {loading && <LoadingSpinner label="Checking stock..." />}

      {!loading && !error && orders.length === 0 && (
        <Card>
          <EmptyState
            title="No orders to check"
            description="Inventory risk is worked out per purchase order. Place one from Supplier Intelligence first."
          />
        </Card>
      )}

      {risk && status && profile && (
        <div data-testid="risk-result">
          <Card
            title={`${risk.component_name} · ${risk.po_number}`}
            actions={<Badge tone={status.tone}>{status.label}</Badge>}
          >
            <div className={`callout callout-${status.tone}`}>
              <span className="callout-icon">{status.tone === 'success' ? <CheckIcon /> : <AlertIcon />}</span>
              <p className="callout-text">{risk.risk_summary}</p>
            </div>
            <Runway risk={risk} />
          </Card>

          <div className="stat-grid">
            <Stat label="Available stock" value={formatNumber(risk.available_stock)} hint="On hand minus reserved" />
            <Stat
              label="Projected at arrival"
              value={formatNumber(risk.projected_stock_at_arrival)}
              tone={risk.projected_stock_at_arrival < 0 ? 'danger' : 'success'}
            />
            <Stat
              label="Production units at risk"
              value={formatNumber(risk.production_units_at_risk)}
              tone={risk.production_units_at_risk > 0 ? 'danger' : 'success'}
            />
            <Stat
              label="Safety stock"
              value={risk.safety_stock_violation ? 'Breached' : 'OK'}
              tone={risk.safety_stock_violation ? 'warning' : 'success'}
              hint={`Minimum ${formatNumber(profile.safety_stock)}`}
            />
          </div>

        </div>
      )}

      {!loading && selectedId && !risk && !error && !noStock && (
        <Card><EmptyState title="No risk data for this order" /></Card>
      )}

      {selected && (risk || noStock) && (
        <StockLevelsCard componentId={selected.component_id} componentName={risk?.component_name}
          onSaved={() => setReload((n) => n + 1)} />
      )}
    </section>
  )
}
