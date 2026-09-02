import { useState, useEffect } from 'react'
import { api } from '../api/client'
import type { PurchaseOrder } from '../api/types'
import { LoadingSpinner } from './LoadingSpinner'
import { ErrorMessage } from './ErrorMessage'

const STATUS_COLORS: Record<string, string> = {
  DRAFT: '#6b7280',
  APPROVED: '#3b82f6',
  PLACED: '#8b5cf6',
  IN_PROGRESS: '#f59e0b',
  DELIVERED: '#10b981',
  CANCELLED: '#ef4444',
}

export function PurchaseOrdersSection() {
  const [orders, setOrders] = useState<PurchaseOrder[]>([])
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

  useEffect(() => { load() }, [])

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

  if (loading) return <LoadingSpinner />
  if (error) return <ErrorMessage message={error} onRetry={load} />

  return (
    <section data-testid="purchase-orders-section">
      <h2>Purchase Orders</h2>
      {orders.length === 0 ? (
        <p className="empty-state">No purchase orders yet.</p>
      ) : (
        <table className="data-table">
          <thead>
            <tr>
              <th>PO Number</th>
              <th>Component ID</th>
              <th>Supplier ID</th>
              <th>Quantity</th>
              <th>Total Value</th>
              <th>Status</th>
              <th>Promised Date</th>
              <th>Actions</th>
            </tr>
          </thead>
          <tbody>
            {orders.map((po) => (
              <tr key={po.id}>
                <td>{po.po_number}</td>
                <td>{po.component_id}</td>
                <td>{po.supplier_id}</td>
                <td>{po.quantity}</td>
                <td>${po.total_value.toLocaleString()}</td>
                <td>
                  <span
                    className="status-badge"
                    style={{ backgroundColor: STATUS_COLORS[po.status] || '#6b7280' }}
                  >
                    {po.status}
                  </span>
                </td>
                <td>
                  {po.promised_delivery_date
                    ? new Date(po.promised_delivery_date).toLocaleDateString()
                    : '—'}
                </td>
                <td>
                  {confirmId === po.id ? (
                    <div className="delete-confirm">
                      <span>Delete?</span>
                      <button
                        className="btn btn-danger btn-sm"
                        onClick={() => handleDelete(po.id)}
                        disabled={deletingId === po.id}
                      >
                        {deletingId === po.id ? '...' : 'Yes'}
                      </button>
                      <button
                        className="btn btn-sm"
                        onClick={() => setConfirmId(null)}
                        disabled={deletingId === po.id}
                      >
                        No
                      </button>
                    </div>
                  ) : (
                    <button
                      className="btn btn-danger btn-sm"
                      onClick={() => setConfirmId(po.id)}
                      disabled={po.status !== 'DRAFT' && po.status !== 'CANCELLED'}
                      title={
                        po.status !== 'DRAFT' && po.status !== 'CANCELLED'
                          ? 'Only DRAFT or CANCELLED orders can be deleted'
                          : 'Delete this order'
                      }
                    >
                      Delete
                    </button>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}
