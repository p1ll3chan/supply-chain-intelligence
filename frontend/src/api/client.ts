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
  DeliveriesResponse,
  DeliveryActionResult,
  FleetbaseStatus,
  FleetDriver,
  ShipmentInput,
  TrackingSummary,
  AgentRun,
  BuyerProfile,
  ProcurementDocument,
  SupplierMessage,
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
    request<{ quotation_id: number; price: number; currency: string; lead_time_days: number; quality_score: number; moq: number }>(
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

  // Deliveries (Fleetbase runs dispatch, drivers and GPS underneath)
  getDeliveries: () => request<DeliveriesResponse>('/deliveries'),
  getFleetbaseStatus: () => request<FleetbaseStatus>('/integrations/fleetbase/status'),
  getDrivers: () => request<FleetDriver[]>('/integrations/fleetbase/drivers'),
  addDriver: (name: string, phone?: string) =>
    request<FleetDriver>('/integrations/fleetbase/drivers', {
      method: 'POST',
      body: JSON.stringify({ name, phone: phone || null }),
    }),
  registerShipment: (poId: number, body: ShipmentInput) =>
    request<TrackingSummary>(`/purchase-orders/${poId}/shipment`, { method: 'POST', body: JSON.stringify(body) }),
  sendToFleetbase: (poId: number) =>
    request<{ fleetbase_order_id: string }>(`/purchase-orders/${poId}/fleetbase-order`, { method: 'POST' }),
  syncDelivery: (poId: number) =>
    request<DeliveryActionResult>(`/purchase-orders/${poId}/fleetbase-sync`, { method: 'POST' }),
  dispatchDelivery: (poId: number, driverId: string) =>
    request<DeliveryActionResult>(`/purchase-orders/${poId}/fleetbase-dispatch`, {
      method: 'POST',
      body: JSON.stringify({ driver_id: driverId }),
    }),
  completeDelivery: (poId: number) =>
    request<DeliveryActionResult>(`/purchase-orders/${poId}/fleetbase-complete`, { method: 'POST' }),
  failDelivery: (poId: number, reason: string, outcome: string) =>
    request<DeliveryActionResult>(`/purchase-orders/${poId}/fleetbase-fail`, {
      method: 'POST',
      body: JSON.stringify({ reason, outcome }),
    }),

  // Order Assistant: agent runs, drafted paperwork and supplier messages
  getBuyers: () => request<BuyerProfile[]>('/buyers'),
  runAgent: (goal: string, context: Record<string, number | string | undefined>) =>
    request<AgentRun>('/agent/runs', { method: 'POST', body: JSON.stringify({ goal, context }) }),
  getMessagesForPo: (poId: number) => request<SupplierMessage[]>(`/messages?purchase_order_id=${poId}`),
  getDocument: (docId: number) => request<ProcurementDocument>(`/paperwork/${docId}`),
  approveMessage: (messageId: number) =>
    request<SupplierMessage>(`/messages/${messageId}/approve`, { method: 'POST', body: JSON.stringify({}) }),
  sendMessage: (messageId: number) =>
    request<SupplierMessage>(`/messages/${messageId}/send`, { method: 'POST' }),
}
