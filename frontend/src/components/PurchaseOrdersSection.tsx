import { useState, useEffect } from 'react'
import { api } from '../api/client'
import type { Component, POStatus, PurchaseOrder } from '../api/types'
import { LoadingSpinner } from './LoadingSpinner'
import { ErrorMessage } from './ErrorMessage'
import { Badge, Card, EmptyState, PageHeader, Stat, formatDate, formatMoney, formatNumber, type Tone } from './ui'
import { useSession } from '../auth/session'

export const STATUS_TONES: Record<POStatus, Tone> = {
  DRAFT: 'neutral',
  APPROVED: 'info',
  PLACED: 'accent',
  IN_PROGRESS: 'warning',
  DELIVERED: 'success',
  CANCELLED: 'danger',
}

export function statusLabel(status: string): string {
  const s = status.replace(/_/g, ' ').toLowerCase()
  return s.charAt(0).toUpperCase() + s.slice(1)
}

const OPEN: POStatus[] = ['DRAFT', 'APPROVED', 'PLACED', 'IN_PROGRESS']

export function PurchaseOrdersSection() {
  const { can } = useSession()
  const canDelete = can('po.create')
  const [orders, setOrders] = useState<PurchaseOrder[]>([])
  const [componentNames, setComponentNames] = useState<Record<number, string>>({})
  const [loading, setLoading] = useState(true)
  const [error, setError] = useState<string | null>(null)
  const [deletingId, setDeletingId] = useState<number | null>(null)
  const [confirmId, setConfirmId] = useState<number | null>(null)

  const load = () => {
    setLoading(true)
    setError(null)
    api.getPurchaseOrders()
      .then(setOrders)
      .catch((e) => setError(e.message))
      .finally(() => setLoading(false))
  }

  useEffect(() => {
    load()
    // Names are a nicety; the table still works with ids if this fails
    api.getComponents()
      .then((list: Component[]) =>
        setComponentNames(Object.fromEntries(list.map((c) => [c.id, c.component_name]))),
      )
      .catch(() => {})
  }, [])

  const handleDelete = async (poId: number) => {
    setDeletingId(poId)
    try {
      await api.deletePurchaseOrder(poId)
      setOrders((prev) => prev.filter((o) => o.id !== poId))
      setConfirmId(null)
    } catch (e: any) {
      setError(e.message)
    } finally {
      setDeletingId(null)
    }
  }

  const header = (
    <PageHeader
      title="Purchase Orders"
      description="Every order placed with a supplier and where it stands."
    />
  )

  if (loading) return <section data-testid="purchase-orders-section">{header}<LoadingSpinner /></section>
  if (error) return <section data-testid="purchase-orders-section">{header}<ErrorMessage message={error} onRetry={load} /></section>

  const open = orders.filter((o) => OPEN.includes(o.status))
  // Totals per currency: rupees and dollars are never added together
  const committedByCurrency = orders
    .filter((o) => o.status !== 'CANCELLED')
    .reduce<Record<string, number>>((acc, o) => {
      const cur = o.currency ?? 'USD'
      acc[cur] = (acc[cur] ?? 0) + o.total_value
      return acc
    }, {})
  const committed = Object.entries(committedByCurrency)
    .map(([cur, total]) => formatMoney(total, cur))
    .join(' + ') || formatMoney(0)
  const delivered = orders.filter((o) => o.status === 'DELIVERED').length

  return (
    <section data-testid="purchase-orders-section">
      {header}

      {orders.length === 0 ? (
        <Card>
          <EmptyState
            title="No purchase orders yet"
            description={can('po.create')
              ? 'Pick a supplier on the Supplier Intelligence page and place an order to see it here.'
              : 'Orders placed by owners, admins and procurement staff appear here.'}
          />
        </Card>
      ) : (
        <>
          <div className="stat-grid">
            <Stat label="Total orders" value={orders.length} />
            <Stat label="Open" value={open.length} hint="Draft, approved, placed or in progress" />
            <Stat label="Delivered" value={delivered} tone={delivered > 0 ? 'success' : undefined} />
            <Stat label="Committed value" value={committed} hint="Excludes cancelled orders" />
          </div>

          <Card title="All orders" flush>
            <div className="table-scroll">
              <table className="data-table">
                <thead>
                  <tr>
                    <th>PO number</th>
                    <th>Component</th>
                    <th>Supplier</th>
                    <th className="num">Quantity</th>
                    <th className="num">Value</th>
                    <th>Status</th>
                    <th>Promised</th>
                    {canDelete && <th><span className="sr-only">Actions</span></th>}
                  </tr>
                </thead>
                <tbody>
                  {orders.map((po) => {
                    const deletable = po.status === 'DRAFT' || po.status === 'CANCELLED'
                    return (
                      <tr key={po.id}>
                        <td className="cell-mono">{po.po_number}</td>
                        <td className="cell-strong">
                          {componentNames[po.component_id] ?? `Component #${po.component_id}`}
                        </td>
                        <td className="cell-muted">{po.supplier_name ?? `Supplier #${po.supplier_id}`}</td>
                        <td className="num">{formatNumber(po.quantity)}</td>
                        <td className="num">
                          {formatMoney(po.total_value, po.currency)}
                          {po.org_currency && po.org_currency !== po.currency && po.total_value_org != null && (
                            <span className="cell-muted cell-sub"
                              title={`At ${po.fx_rate} ${po.org_currency} per ${po.currency}, rate of ${po.fx_rate_date}, fixed when the order was created`}>
                              ≈ {formatMoney(po.total_value_org, po.org_currency)}
                            </span>
                          )}
                        </td>
                        <td>
                          <Badge tone={STATUS_TONES[po.status] ?? 'neutral'}>{statusLabel(po.status)}</Badge>
                        </td>
                        <td>{formatDate(po.promised_delivery_date)}</td>
                        {canDelete && <td className="cell-actions">
                          {confirmId === po.id ? (
                            <span className="inline-confirm">
                              <span>Delete?</span>
                              <button
                                className="btn btn-danger btn-sm"
                                onClick={() => handleDelete(po.id)}
                                disabled={deletingId === po.id}
                              >
                                {deletingId === po.id ? 'Deleting...' : 'Delete'}
                              </button>
                              <button
                                className="btn btn-secondary btn-sm"
                                onClick={() => setConfirmId(null)}
                                disabled={deletingId === po.id}
                              >
                                Keep
                              </button>
                            </span>
                          ) : (
                            <button
                              className="btn btn-ghost btn-sm"
                              onClick={() => setConfirmId(po.id)}
                              disabled={!deletable}
                              title={deletable ? 'Delete this order' : 'Only draft or cancelled orders can be deleted'}
                            >
                              Delete
                            </button>
                          )}
                        </td>}
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          </Card>
        </>
      )}
    </section>
  )
}
