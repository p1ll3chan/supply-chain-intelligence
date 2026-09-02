import type {
  Component,
  SupplierComponent,
  RankedSupplier,
  PurchaseOrder,
  PredictionResponse,
  SupplyChainEvent,
  PredictionHistoryEntry,
  InventoryRiskResponse,
  IntelligenceReport,
} from './types'

const BASE = '/api/v1'

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { 'Content-Type': 'application/json', ...options?.headers },
    ...options,
  })
  if (!res.ok) {
    const body = await res.json().catch(() => ({ detail: res.statusText }))
    throw new Error(body.detail || `Request failed: ${res.status}`)
  }
  return res.json()
}

export const api = {
  // Components
  getComponents: () => request<Component[]>('/components'),
  getComponent: (id: number) => request<Component>(`/components/${id}`),
  importComponents: async (file: File): Promise<Component[]> => {
    const formData = new FormData()
    formData.append('file', file)
    const res = await fetch(`${BASE}/components/import`, {
      method: 'POST',
      body: formData,
    })
    if (!res.ok) {
      const body = await res.json().catch(() => ({ detail: res.statusText }))
      throw new Error(body.detail || `Import failed: ${res.status}`)
    }
    return res.json()
  },

  // Supplier Intelligence
  getSuppliersForComponent: (componentId: number) =>
    request<SupplierComponent[]>(`/components/${componentId}/suppliers`),
  getSupplierRanking: (componentId: number) =>
    request<RankedSupplier[]>(`/components/${componentId}/supplier-ranking`),
  querySupplierIntelligence: (supplierId: number, query: string) =>
    request<IntelligenceReport>(`/suppliers/${supplierId}/query`, {
      method: 'POST',
      body: JSON.stringify({ query, top_k: 5 }),
    }),

  // Purchase Orders
  getPurchaseOrders: () => request<PurchaseOrder[]>('/purchase-orders'),
  getPurchaseOrder: (id: number) => request<PurchaseOrder>(`/purchase-orders/${id}`),
  deletePurchaseOrder: (id: number) =>
    request<void>(`/purchase-orders/${id}`, { method: 'DELETE' }),
  createPurchaseOrder: (data: {
    component_id: number
    supplier_id: number
    quotation_id: number
    quantity: number
    unit_price: number
    required_inventory_date: string
    promised_delivery_date?: string
  }) => request<PurchaseOrder>('/purchase-orders', {
    method: 'POST',
    body: JSON.stringify(data),
  }),
  getQuotationForSupplier: (componentId: number, supplierId: number) =>
    request<{ quotation_id: number; price: number; lead_time_days: number; quality_score: number; moq: number }>(
      `/purchase-orders/quotations/by-supplier/${componentId}/${supplierId}`
    ),
  updatePOStatus: (poId: number, status: string) =>
    request<PurchaseOrder>(`/purchase-orders/${poId}/status`, {
      method: 'PATCH',
      body: JSON.stringify({ status }),
    }),

  // Supply Chain Events
  createEvent: (poId: number, eventType: string, payload: Record<string, unknown>) =>
    request<{ event_id: number; status: string; updated_prediction: Record<string, unknown> }>(
      `/purchase-orders/${poId}/events`,
      { method: 'POST', body: JSON.stringify({ event_type: eventType, payload }) }
    ),

  // ML Prediction
  getPrediction: (poId: number) =>
    request<PredictionResponse>(`/ml/purchase-orders/${poId}/prediction`),

  // Supply Chain Events
  getEvents: (poId: number) =>
    request<SupplyChainEvent[]>(`/purchase-orders/${poId}/events`),
  getPredictionHistory: (poId: number) =>
    request<PredictionHistoryEntry[]>(`/purchase-orders/${poId}/prediction-history`),

  // Inventory Risk
  getInventoryRisk: (poId: number) =>
    request<InventoryRiskResponse>(`/purchase-orders/${poId}/inventory-risk`),
}
