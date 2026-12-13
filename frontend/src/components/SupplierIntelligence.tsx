import { useState, useEffect } from 'react'
import { api } from '../api/client'
import type { Component, RankedSupplier, IntelligenceReport, PurchaseOrder } from '../api/types'
import { LoadingSpinner } from './LoadingSpinner'
import { ErrorMessage } from './ErrorMessage'

export function SupplierIntelligence() {
  const [components, setComponents] = useState<Component[]>([])
  const [selectedId, setSelectedId] = useState<number | null>(null)
  const [ranking, setRanking] = useState<RankedSupplier[]>([])
  const [report, setReport] = useState<IntelligenceReport | null>(null)
  const [query, setQuery] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // PO creation state
  const [selectedSupplier, setSelectedSupplier] = useState<RankedSupplier | null>(null)
  const [creating, setCreating] = useState(false)
  const [createdPO, setCreatedPO] = useState<PurchaseOrder | null>(null)
  const [poError, setPoError] = useState<string | null>(null)

  useEffect(() => {
    api.getComponents().then(setComponents).catch(() => {})
  }, [])

  useEffect(() => {
    if (!selectedId) return
    setLoading(true)
    setError(null)
    setReport(null)
    setSelectedSupplier(null)
    setCreatedPO(null)
    api.getSupplierRanking(selectedId)
      .then(setRanking)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false))
  }, [selectedId])

  const handleQuery = () => {
    if (!selectedId || ranking.length === 0) return
    setLoading(true)
    api.querySupplierIntelligence(ranking[0].supplier_id, query)
      .then(setReport)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false))
  }

  const handleSelectSupplier = async (supplier: RankedSupplier) => {
    if (!selectedId) return
    setSelectedSupplier(supplier)
    setCreatedPO(null)
    setPoError(null)
    setCreating(true)
    try {
      // Look up quotation for this supplier-component pair
      const quot = await api.getQuotationForSupplier(selectedId, supplier.supplier_id)
      // Create PO with default quantity (component's required quantity)
      const comp = components.find((c) => c.id === selectedId)!
      const po = await api.createPurchaseOrder({
        component_id: selectedId,
        supplier_id: supplier.supplier_id,
        quotation_id: quot.quotation_id,
        quantity: comp.quantity_required,
        unit_price: quot.price,
        required_inventory_date: comp.required_date,
      })
      // Auto-approve and place the PO
      await api.updatePOStatus(po.id, 'APPROVED')
      const placed = await api.updatePOStatus(po.id, 'PLACED')
      setCreatedPO(placed)
    } catch (e: any) {
      setPoError(e.message)
    } finally {
      setCreating(false)
    }
  }

  const selectedComp = components.find((c) => c.id === selectedId)

  return (
    <section data-testid="supplier-intelligence-section">
      <h2>Supplier Intelligence</h2>

      <div className="controls">
        <label>
          Select Component:
          <select
            value={selectedId ?? ''}
            onChange={(e) => setSelectedId(Number(e.target.value) || null)}
          >
            <option value="">-- choose --</option>
            {components.map((c) => (
              <option key={c.id} value={c.id}>{c.component_name}</option>
            ))}
          </select>
        </label>
      </div>

      {loading && <LoadingSpinner />}
      {error && <ErrorMessage message={error} />}

      {!loading && ranking.length > 0 && (
        <>
          <h3>Supplier Rankings — {selectedComp?.component_name}</h3>
          <table className="data-table">
            <thead>
              <tr>
                <th>Rank</th>
                <th>Supplier</th>
                <th>Final Score</th>
                {Object.keys(ranking[0].normalized_scores).map((key) => (
                  <th key={key}>{key}</th>
                ))}
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {ranking.map((r) => (
                <tr
                  key={r.supplier_id}
                  className={selectedSupplier?.supplier_id === r.supplier_id ? 'row-selected' : ''}
                >
                  <td>{r.rank}</td>
                  <td>{r.supplier_name}</td>
                  <td>{r.final_score.toFixed(2)}</td>
                  {Object.values(r.normalized_scores).map((v, i) => (
                    <td key={i}>{v.toFixed(2)}</td>
                  ))}
                  <td>
                    <button
                      className="btn btn-primary btn-sm"
                      onClick={() => handleSelectSupplier(r)}
                      disabled={creating}
                    >
                      {creating && selectedSupplier?.supplier_id === r.supplier_id
                        ? 'Creating...'
                        : createdPO?.supplier_id === r.supplier_id
                          ? 'Selected'
                          : 'Select & Order'}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>

          {createdPO && (
            <div className="po-created-banner">
              <strong>Purchase Order Created!</strong>{' '}
              {createdPO.po_number} — ${createdPO.total_value.toFixed(2)} — Status: {createdPO.status}
            </div>
          )}
          {poError && <ErrorMessage message={poError} />}

          <div className="rag-query">
            <h3>RAG Intelligence Query</h3>
            <div className="query-controls">
              <input
                type="text"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="Ask about this supplier..."
              />
              <button onClick={handleQuery} disabled={!query.trim()}>
                Query
              </button>
            </div>
            {report && (
              <div className="intelligence-report">
                <h4>Report for {report.supplier_name}</h4>
                {report.notices && report.notices.length > 0 && (
                  <div className="report-notice" role="status">
                    {report.notices.map((n) => (
                      <div key={n}>{n}</div>
                    ))}
                  </div>
                )}
                <pre>{report.report}</pre>
                {report.sources.length > 0 && (
                  <div>
                    <strong>Sources:</strong> {report.sources.length} document chunks
                  </div>
                )}
              </div>
            )}
          </div>
        </>
      )}

      {!loading && selectedId && ranking.length === 0 && !error && (
        <p className="empty-state">No rankings available for this component.</p>
      )}
    </section>
  )
}
