import { useState, useEffect } from 'react'
import { api } from '../api/client'
import type { Component, RankedSupplier, IntelligenceReport, PurchaseOrder } from '../api/types'
import { LoadingSpinner } from './LoadingSpinner'
import { ErrorMessage } from './ErrorMessage'
import { ReportView } from './ReportView'
import { OrderAssistant } from './OrderAssistant'
import {
  Badge,
  Card,
  EmptyState,
  PageHeader,
  ScoreBar,
  SelectField,
  formatMoney,
  formatNumber,
  metricLabel,
  scoreTone,
} from './ui'
import { AlertIcon, CheckIcon, SparkIcon } from './icons'
import { useSession } from '../auth/session'

const SUGGESTED_QUESTIONS = [
  'What are the risks?',
  'How reliable are their lead times?',
  'Any quality or compliance concerns?',
]

export function SupplierIntelligence() {
  const { can } = useSession()
  // Ordering here creates the PO and then approves and places it in one go
  const canOrder = can('po.create') && can('po.approve')
  const canAsk = can('ai.use')
  const [components, setComponents] = useState<Component[]>([])
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [ranking, setRanking] = useState<RankedSupplier[]>([])
  const [activeSupplierId, setActiveSupplierId] = useState<number | null>(null)
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Intelligence query
  const [query, setQuery] = useState('')
  const [querying, setQuerying] = useState(false)
  const [report, setReport] = useState<IntelligenceReport | null>(null)
  const [queryError, setQueryError] = useState<string | null>(null)

  // Purchase order creation
  const [confirmingOrder, setConfirmingOrder] = useState(false)
  const [creating, setCreating] = useState(false)
  const [createdPO, setCreatedPO] = useState<PurchaseOrder | null>(null)
  const [poError, setPoError] = useState<string | null>(null)

  useEffect(() => {
    api.getComponents()
      .then((list) => {
        setComponents(list)
        // Open on the first component instead of an empty page
        if (list.length > 0) setSelectedId((current) => current ?? list[0].id)
      })
      .catch((e) => setError(e.message))
  }, [])

  /** Switch supplier and clear everything tied to the previous one. */
  const selectSupplier = (supplierId: number | null) => {
    setActiveSupplierId(supplierId)
    setReport(null)
    setQueryError(null)
    setConfirmingOrder(false)
    setCreatedPO(null)
    setPoError(null)
  }

  useEffect(() => {
    if (!selectedId) return
    setLoading(true)
    setError(null)
    setRanking([])
    api.getSupplierRanking(selectedId)
      .then((list) => {
        setRanking(list)
        selectSupplier(list[0]?.supplier_id ?? null)
      })
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false))
  }, [selectedId])

  const selectedComp = components.find((c) => c.id === selectedId)
  const active = ranking.find((r) => r.supplier_id === activeSupplierId) ?? null

  const runQuery = (question: string) => {
    if (!active || !question.trim()) return
    setQuery(question)
    setQuerying(true)
    setQueryError(null)
    api.querySupplierIntelligence(active.supplier_id, question)
      .then(setReport)
      .catch((e) => setQueryError(e.message))
      .finally(() => setQuerying(false))
  }

  const createOrder = async () => {
    if (!selectedId || !active || !selectedComp) return
    setCreating(true)
    setPoError(null)
    try {
      const quot = await api.getQuotationForSupplier(selectedId, active.supplier_id)
      const po = await api.createPurchaseOrder({
        component_id: selectedId,
        supplier_id: active.supplier_id,
        quotation_id: quot.quotation_id,
        quantity: selectedComp.quantity_required,
        unit_price: quot.price,
        required_inventory_date: selectedComp.required_date,
      })
      await api.updatePOStatus(po.id, 'APPROVED')
      const placed = await api.updatePOStatus(po.id, 'PLACED')
      setCreatedPO(placed)
      setConfirmingOrder(false)
    } catch (e: any) {
      setPoError(e.message)
    } finally {
      setCreating(false)
    }
  }

  const picker = (
    <SelectField
      label="Component"
      value={selectedId}
      onChange={setSelectedId}
      placeholder="Choose a component"
      options={components.map((c) => ({ value: c.id, label: c.component_name }))}
    />
  )

  return (
    <section data-testid="supplier-intelligence-section">
      <PageHeader
        title="Supplier Intelligence"
        description="Suppliers ranked for a component, with a score breakdown and an AI read on each one."
        actions={components.length > 0 ? picker : undefined}
      />

      {selectedComp && (
        <OrderAssistant
          key={selectedComp.id}
          component={selectedComp}
          onChooseSupplier={(supplierId) => {
            if (ranking.some((r) => r.supplier_id === supplierId)) selectSupplier(supplierId)
          }}
        />
      )}

      {error && <ErrorMessage message={error} />}
      {loading && <LoadingSpinner label="Ranking suppliers..." />}

      {!loading && !error && components.length === 0 && (
        <Card>
          <EmptyState
            title="No components to rank suppliers for"
            description="Import your bill of materials on the Components page first."
          />
        </Card>
      )}

      {!loading && selectedId && ranking.length === 0 && !error && (
        <Card>
          <EmptyState
            title="No rankings for this component yet"
            description="Suppliers appear here once they have been discovered, quoted and scored."
          />
        </Card>
      )}

      {!loading && ranking.length > 0 && active && (
        <div className="split">
          <Card
            title="Ranked suppliers"
            subtitle={`${ranking.length} scored for ${selectedComp?.component_name ?? 'this component'}`}
            flush
            className="split-side"
          >
            <ol className="rank-list">
              {ranking.map((r) => (
                <li key={r.supplier_id}>
                  <button
                    className={`rank-item ${r.supplier_id === active.supplier_id ? 'active' : ''}`}
                    onClick={() => selectSupplier(r.supplier_id)}
                    aria-pressed={r.supplier_id === active.supplier_id}
                  >
                    <span className={`rank-num ${r.rank === 1 ? 'top' : ''}`}>{r.rank}</span>
                    <span className="rank-main">
                      <span className="rank-name">{r.supplier_name}</span>
                      <ScoreBar value={r.final_score} />
                    </span>
                    <span className="rank-score">{r.final_score.toFixed(1)}</span>
                  </button>
                </li>
              ))}
            </ol>
          </Card>

          <div className="split-main">
            <Card
              title={active.supplier_name}
              subtitle={
                <>
                  Rank {active.rank} of {ranking.length}
                  {active.rank === 1 && <> · <Badge tone="success">Top pick</Badge></>}
                </>
              }
              actions={
                <div className="score-pill">
                  <span className="score-pill-value">{active.final_score.toFixed(1)}</span>
                  <span className="score-pill-label">/ 100</span>
                </div>
              }
            >
              <div className="metric-list">
                {Object.entries(active.normalized_scores)
                  .sort(([, a], [, b]) => b - a)
                  .map(([key, value]) => (
                    <div className="metric-row" key={key}>
                      <span className="metric-name">{metricLabel(key)}</span>
                      <ScoreBar value={value} />
                      <span className={`metric-num tone-${scoreTone(value)}`}>{value.toFixed(1)}</span>
                    </div>
                  ))}
              </div>

              <div className="order-box">
                {createdPO ? (
                  <div className="callout callout-success" role="status">
                    <span className="callout-icon"><CheckIcon /></span>
                    <p className="callout-text">
                      <strong>{createdPO.po_number}</strong> placed with {active.supplier_name} for{' '}
                      {formatNumber(createdPO.quantity)} units, {formatMoney(createdPO.total_value, createdPO.currency)}.
                      Track it under Purchase Orders.
                    </p>
                  </div>
                ) : confirmingOrder ? (
                  <div className="confirm-box">
                    <p>
                      Place an order with <strong>{active.supplier_name}</strong> for{' '}
                      <strong>
                        {formatNumber(selectedComp?.quantity_required ?? 0)} {selectedComp?.unit}
                      </strong>{' '}
                      of {selectedComp?.component_name} at their quoted price? The order is approved
                      and placed straight away.
                    </p>
                    <div className="btn-row">
                      <button className="btn btn-primary" onClick={createOrder} disabled={creating}>
                        {creating ? 'Placing order...' : 'Confirm order'}
                      </button>
                      <button
                        className="btn btn-secondary"
                        onClick={() => setConfirmingOrder(false)}
                        disabled={creating}
                      >
                        Cancel
                      </button>
                    </div>
                  </div>
                ) : canOrder ? (
                  <button className="btn btn-primary" onClick={() => setConfirmingOrder(true)}>
                    Order from {active.supplier_name}
                  </button>
                ) : (
                  <p className="cell-muted">Owners, admins and procurement managers can place orders.</p>
                )}
                {poError && <ErrorMessage message={poError} />}
              </div>
            </Card>

            <Card
              title={<span className="title-with-icon"><SparkIcon /> Ask about {active.supplier_name}</span>}
              subtitle="Combines their scores with supplier documents and web results when available."
            >
              {canAsk ? (
              <>
              <form
                className="ask-form"
                onSubmit={(e) => {
                  e.preventDefault()
                  runQuery(query)
                }}
              >
                <input
                  type="text"
                  value={query}
                  onChange={(e) => setQuery(e.target.value)}
                  placeholder={`Ask about ${active.supplier_name}...`}
                  aria-label={`Question about ${active.supplier_name}`}
                />
                <button type="submit" className="btn btn-primary" disabled={!query.trim() || querying}>
                  {querying ? 'Analysing...' : 'Ask'}
                </button>
              </form>
              <div className="chips">
                {SUGGESTED_QUESTIONS.map((q) => (
                  <button key={q} className="chip" onClick={() => runQuery(q)} disabled={querying}>
                    {q}
                  </button>
                ))}
              </div>
              </>
              ) : (
                <p className="cell-muted">Your role can't ask the AI about suppliers. Owners, admins and procurement staff can.</p>
              )}

              {querying && <LoadingSpinner label="Building report..." />}
              {queryError && <ErrorMessage message={queryError} />}

              {report && !querying && (
                <div className="report-wrap">
                  {report.notices && report.notices.length > 0 && (
                    <div className="callout callout-warning" role="status">
                      <span className="callout-icon"><AlertIcon /></span>
                      <div className="callout-text">
                        {report.notices.map((n) => (
                          <p key={n}>{n}</p>
                        ))}
                      </div>
                    </div>
                  )}
                  <ReportView text={report.report} />
                  <p className="report-sources">
                    {report.generated_by ? `Written by ${report.generated_by}` : 'Offline summary from scores'}
                  </p>
                  {report.sources.length > 0 && (
                    <p className="report-sources">
                      Based on {report.sources.length} source{report.sources.length === 1 ? '' : 's'}.
                    </p>
                  )}
                </div>
              )}
            </Card>
          </div>
        </div>
      )}
    </section>
  )
}
