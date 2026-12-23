import type {
  Component,
  SupplierComponent,
  RankedSupplier,
  PurchaseOrder,
  PredictionResponse,
  SupplyChainEvent,
  PredictionHistoryEntry,
  InventoryRiskResponse, StockLevels,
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
  Me,
  CurrentOrganization,
  OrganizationInput,
  Member,
  Invitation,
  AccountSession,
  AuditEntry,
  InvitationPreview,
  NotificationList,
  AppNotification,
  Preferences,
  PreferenceOptions,
  ExchangeRate,
  BillingOverview,
  AIUsageSummary,
} from './types'

const json = (body: unknown) => JSON.stringify(body)

/** Accounts, sessions and organizations (see docs/AUTHENTICATION.md). */
export const authApi = {
  me: () => request<Me>('/auth/me'),
  register: (email: string, password: string, full_name: string) =>
    request<{ message: string }>('/auth/register', { method: 'POST', body: json({ email, password, full_name }) }),
  verifyEmail: (token: string) =>
    request<{ message: string }>('/auth/verify-email', { method: 'POST', body: json({ token }) }),
  resendVerification: (email: string) =>
    request<{ message: string }>('/auth/resend-verification', { method: 'POST', body: json({ email }) }),
  login: (email: string, password: string) =>
    request<Me>('/auth/login', { method: 'POST', body: json({ email, password }) }),
  logout: () => request<{ message: string }>('/auth/logout', { method: 'POST' }),
  logoutAll: () => request<{ message: string }>('/auth/logout-all', { method: 'POST' }),
  forgotPassword: (email: string) =>
    request<{ message: string }>('/auth/forgot-password', { method: 'POST', body: json({ email }) }),
  resetPassword: (token: string, new_password: string) =>
    request<{ message: string }>('/auth/reset-password', { method: 'POST', body: json({ token, new_password }) }),
  changePassword: (current_password: string, new_password: string) =>
    request<{ message: string }>('/auth/change-password', {
      method: 'POST', body: json({ current_password, new_password }),
    }),
  updateProfile: (full_name: string) => request<Me>('/auth/me', { method: 'PATCH', body: json({ full_name }) }),
  switchOrganization: (organization_id: number) =>
    request<Me>('/auth/active-organization', { method: 'POST', body: json({ organization_id }) }),
  sessions: () => request<AccountSession[]>('/auth/sessions'),
  revokeSession: (id: number) => request<{ message: string }>(`/auth/sessions/${id}`, { method: 'DELETE' }),

  createOrganization: (body: OrganizationInput & { name: string }) =>
    request<CurrentOrganization>('/organizations', { method: 'POST', body: json(body) }),
  currentOrganization: () => request<CurrentOrganization>('/organizations/current'),
  updateOrganization: (body: Partial<OrganizationInput>) =>
    request<CurrentOrganization>('/organizations/current', { method: 'PATCH', body: json(body) }),
  members: () => request<Member[]>('/organizations/current/members'),
  changeRole: (membershipId: number, role: string) =>
    request<Member>(`/organizations/current/members/${membershipId}`, { method: 'PATCH', body: json({ role }) }),
  removeMember: (membershipId: number) =>
    request<{ message: string }>(`/organizations/current/members/${membershipId}`, { method: 'DELETE' }),
  invitations: () => request<Invitation[]>('/organizations/current/invitations'),
  invite: (email: string, role: string) =>
    request<Invitation>('/organizations/current/invitations', { method: 'POST', body: json({ email, role }) }),
  revokeInvitation: (id: number) =>
    request<{ message: string }>(`/organizations/current/invitations/${id}`, { method: 'DELETE' }),
  previewInvitation: (token: string) =>
    request<InvitationPreview>('/invitations/preview', { method: 'POST', body: json({ token }) }),
  acceptInvitation: (token: string) =>
    request<CurrentOrganization>('/invitations/accept', { method: 'POST', body: json({ token }) }),
  auditLog: () => request<AuditEntry[]>('/organizations/current/audit-log'),

  notifications: () => request<NotificationList>('/notifications'),
  markNotificationRead: (id: number) =>
    request<AppNotification>(`/notifications/${id}/read`, { method: 'POST' }),
  markAllNotificationsRead: () => request<{ marked_read: number }>('/notifications/read-all', { method: 'POST' }),

  preferences: () => request<Preferences>('/organizations/current/preferences'),
  preferenceOptions: () => request<PreferenceOptions>('/organizations/current/preferences/options'),
  updatePreferences: (p: Preferences) =>
    request<Preferences>('/organizations/current/preferences', { method: 'PUT', body: json(p) }),

  exchangeRates: () => request<ExchangeRate[]>('/exchange-rates'),
  addExchangeRate: (r: { base_currency: string; quote_currency: string; rate: string; effective_date: string }) =>
    request<ExchangeRate>('/exchange-rates', { method: 'POST', body: json(r) }),
  deleteExchangeRate: (id: number) => request<void>(`/exchange-rates/${id}`, { method: 'DELETE' }),

  billing: () => request<BillingOverview>('/billing'),
  checkout: (plan: string) => request<{ url: string }>('/billing/checkout', { method: 'POST', body: json({ plan }) }),
  billingPortal: () => request<{ url: string }>('/billing/portal', { method: 'POST' }),
  aiUsage: () => request<AIUsageSummary>('/billing/ai-usage'),
}

const BASE = '/api/v1'
const CSRF_COOKIE = 'sci_csrf'
const SAFE_METHODS = ['GET', 'HEAD', 'OPTIONS']

/** Fired when the server says the session is gone, so the app can show sign-in. */
export const SESSION_EXPIRED_EVENT = 'sci:session-expired'

/** An API error that keeps the HTTP status, so callers can react to 401/403/409. */
export class ApiError extends Error {
  status: number
  constructor(message: string, status: number) {
    super(message)
    this.name = 'ApiError'
    this.status = status
  }
}

function csrfToken(): string | null {
  const match = document.cookie.split('; ').find((c) => c.startsWith(`${CSRF_COOKIE}=`))
  return match ? decodeURIComponent(match.slice(CSRF_COOKIE.length + 1)) : null
}

/** Session cookie is HttpOnly and sent automatically; writes also echo the CSRF cookie. */
function authHeaders(method: string): Record<string, string> {
  if (SAFE_METHODS.includes(method.toUpperCase())) return {}
  const token = csrfToken()
  return token ? { 'X-CSRF-Token': token } : {}
}

async function failure(res: Response, fallback: string): Promise<ApiError> {
  const body = await res.json().catch(() => ({ detail: res.statusText }))
  const detail = typeof body.detail === 'string' ? body.detail
    : Array.isArray(body.detail) ? body.detail.map((d: { msg?: string }) => d.msg?.replace(/^Value error, /, '')).filter(Boolean).join('; ')
    // {message, problems}: e.g. a password that is too weak, with the reasons
    : body.detail && typeof body.detail.message === 'string'
      ? [body.detail.message, ...(Array.isArray(body.detail.problems) ? body.detail.problems : [])].join(' ')
    : ''
  if (res.status === 401) window.dispatchEvent(new Event(SESSION_EXPIRED_EVENT))
  return new ApiError(detail || `${fallback}: ${res.status}`, res.status)
}

async function request<T>(path: string, options?: RequestInit): Promise<T> {
  const method = options?.method ?? 'GET'
  const res = await fetch(`${BASE}${path}`, {
    ...options,
    credentials: 'same-origin',
    headers: { 'Content-Type': 'application/json', ...authHeaders(method), ...options?.headers },
  })
  if (!res.ok) throw await failure(res, 'Request failed')
  if (res.status === 204) return undefined as T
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
      credentials: 'same-origin',
      headers: authHeaders('POST'),
    })
    if (!res.ok) throw await failure(res, 'Import failed')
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
  getStockLevels: (componentId: number) => request<StockLevels>(`/components/${componentId}/inventory`),
  setStockLevels: (componentId: number, levels: StockLevels) =>
    request<StockLevels>(`/components/${componentId}/inventory`, { method: 'PUT', body: JSON.stringify(levels) }),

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
