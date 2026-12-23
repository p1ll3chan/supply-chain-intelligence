export interface Component {
  id: number
  component_name: string
  component_category: string
  quantity_required: number
  unit: string
  required_date: string
  created_at: string
}

export interface Supplier {
  id: number
  supplier_name: string
  website: string | null
  contact_email: string | null
  contact_phone: string | null
  location: string | null
  discovered_at: string
}

export interface SupplierComponent {
  supplier_id: number
  component_id: number
  confidence_score: number
  discovery_source: string | null
  verification_status: string
  supplier: Supplier
}

export interface RankedSupplier {
  rank: number
  supplier_id: number
  supplier_name: string
  final_score: number
  normalized_scores: Record<string, number>
}

export type POStatus = 'DRAFT' | 'APPROVED' | 'PLACED' | 'IN_PROGRESS' | 'DELIVERED' | 'CANCELLED'

export interface PurchaseOrder {
  id: number
  po_number: string
  component_id: number
  supplier_id: number
  quotation_id: number
  quantity: number
  unit_price: number
  total_value: number
  order_date: string
  required_inventory_date: string
  promised_delivery_date: string | null
  status: POStatus
  created_at: string
  updated_at: string | null
  /** Currency of the supplier's quotation */
  currency?: string
  /** Snapshot in the workspace's currency, taken when the order was created (null: no rate on file) */
  org_currency?: string | null
  fx_rate?: number | null
  fx_rate_date?: string | null
  total_value_org?: number | null
  supplier_name?: string | null
}

export interface PredictionResponse {
  purchase_order_id: number
  po_number: string
  predicted_arrival_date: string
  predicted_days_remaining: number
  delay_probability: number
  risk_level: string
  is_predicted_late: boolean
  required_inventory_date: string | null
  order_date: string
  model_info: Record<string, unknown>
}

export type EventType =
  | 'PRODUCTION_PROGRESS_UPDATED'
  | 'SUPPLIER_DELAY'
  | 'QUALITY_FAILURE'
  | 'SHIPMENT_DISPATCHED'
  | 'TRANSIT_DELAY'
  | 'WAREHOUSE_DELAY'

export interface SupplyChainEvent {
  id: number
  purchase_order_id: number
  event_type: EventType
  event_timestamp: string
  payload: Record<string, unknown>
  created_at: string
}

export interface PredictionHistoryEntry {
  id: number
  purchase_order_id: number
  predicted_arrival_date: string
  predicted_days_remaining: number
  delay_probability: number
  risk_level: string
  is_predicted_late: boolean
  triggering_event_id: number | null
  model_info: Record<string, unknown>
  created_at: string
}

export interface StockLevels {
  current_stock: number
  reserved_stock: number
  safety_stock: number
  daily_consumption: number
}

export interface InventoryRiskResponse {
  purchase_order_id: number
  po_number: string
  component_id: number
  component_name: string
  projected_stock_at_arrival: number
  available_stock: number
  days_until_stockout: number
  days_until_arrival: number
  stockout_risk: boolean
  safety_stock_violation: boolean
  production_units_at_risk: number
  is_critical: boolean
  risk_summary: string
  inventory_profile: {
    current_stock: number
    reserved_stock: number
    safety_stock: number
    daily_consumption: number
  }
}

export interface IntelligenceReport {
  supplier_id: number
  supplier_name: string
  final_score: number | null
  normalized_scores: Record<string, number> | null
  retrieved_chunks_count: number
  report: string
  sources: Array<Record<string, unknown>>
  /** Set when an outside AI or search service failed and the report was degraded */
  notices?: string[]
  /** Model that wrote the report; null means the offline summary built from scores */
  generated_by?: string | null
}

// ---- Deliveries / Fleetbase -------------------------------------------------
export interface GeoPoint {
  latitude: number
  longitude: number
}

export interface TrackingSummary {
  shipment_id: number
  purchase_order_id: number
  status: 'PENDING' | 'IN_TRANSIT' | 'STALLED' | 'ARRIVED'
  mode: string
  carrier: string | null
  vehicle_number: string | null
  origin: GeoPoint & { name: string | null }
  destination: GeoPoint & { name: string | null }
  current_position: (GeoPoint & { recorded_at: string }) | null
  total_distance_km: number
  remaining_distance_km: number
  progress_pct: number
  pace_km_per_day: number
  eta: string | null
  required_inventory_date: string | null
  slack_days: number | null
  on_track: boolean
  path: Array<GeoPoint & { recorded_at: string }>
}

export interface PoBrief {
  purchase_order_id: number
  po_number: string
  po_status: POStatus
  component_name: string | null
  quantity: number
  unit: string | null
  supplier_id: number
  supplier_name: string | null
  supplier_location: string | null
  supplier_latitude: number | null
  supplier_longitude: number | null
  required_by: string | null
}

export interface Delivery extends PoBrief {
  shipment_id: number
  provider: string | null
  fleetbase_order_id: string | null
  fleetbase_status: string | null
  tracking_number: string | null
  driver: { id: string; name: string | null } | null
  synced_at: string | null
  tracking: TrackingSummary
}

export interface DeliveriesResponse {
  deliveries: Delivery[]
  ready_to_ship: PoBrief[]
}

export interface FleetDriver {
  id: string
  name: string | null
  phone: string | null
  online: boolean
  status: string | null
  vehicle_name: string | null
  current_order: string | null
  location: GeoPoint | null
  updated_at: string | null
}

export interface FleetbaseStatus {
  configured: boolean
  api_url: string | null
  console_url: string | null
  webhook_signing: boolean
  autosync: { running: boolean; interval_seconds: number; last_run_at: string | null; last_synced: number; last_error: string | null }
  fail_reasons: Record<string, string>
  fail_outcomes: Record<string, string>
}

export interface DeliveryActionResult {
  order_id: string
  fleetbase_status: string | null
  outcome: string
}

export interface ShipmentInput {
  mode?: string
  origin_name?: string
  origin_latitude?: number
  origin_longitude?: number
  destination_name?: string
  destination_latitude?: number
  destination_longitude?: number
}

// ---- Order Assistant (agent, paperwork, messages) ---------------------------
export interface BuyerProfile {
  id: number
  name: string
  company_name: string | null
  delivery_city: string | null
  delivery_address: string | null
  delivery_latitude: number | null
  delivery_longitude: number | null
}

export interface AgentStep {
  tool: string
  arguments: Record<string, unknown>
  ok: boolean
  result: Record<string, any>
}

export interface AgentRun {
  id: number
  goal: string
  mode: 'llm' | 'playbook'
  status: 'running' | 'completed' | 'failed'
  context: Record<string, unknown> | null
  steps: AgentStep[]
  summary: string | null
  created_at: string
  finished_at: string | null
}

export interface Recommendation {
  rank: number
  supplier_id: number
  supplier_name: string
  final_score: number
  explanation: string
  risk_flags: string[]
  has_quotation: boolean
}

export interface SupplierMessage {
  id: number
  supplier_id: number
  direction: string
  channel: string
  status: 'DRAFT' | 'APPROVED' | 'SENT' | 'RECEIVED' | 'FAILED'
  subject: string | null
  body: string
  purchase_order_id: number | null
  document_id: number | null
  created_at: string
  sent_at: string | null
}

export interface ProcurementDocument {
  id: number
  doc_type: string
  status: string
  title: string
  content: string
}

// --- Accounts and organizations ---------------------------------------------------------------

export interface AccountUser {
  id: number
  email: string
  full_name: string | null
  email_verified: boolean
  created_at: string
}

export interface Membership {
  organization_id: number
  organization_name: string
  organization_slug: string
  role: string
  organization_status: string
}

export interface Me {
  user: AccountUser
  memberships: Membership[]
  active_organization_id: number | null
}

export interface OrganizationInput {
  name: string
  country: string | null
  default_currency: string | null
  timezone: string | null
  measurement_system: string | null
  tax_jurisdiction: string | null
}

export interface CurrentOrganization {
  id: number
  name: string
  slug: string
  country: string | null
  default_currency: string
  timezone: string
  measurement_system: string
  tax_jurisdiction: string | null
  plan: string
  status: string
  created_at: string
  updated_at: string
  role: string
  permissions: string[]
}

export interface Member {
  membership_id: number
  user_id: number
  email: string
  full_name: string | null
  role: string
  joined_at: string
}

export interface Invitation {
  id: number
  email: string
  role: string
  expires_at: string
  created_at: string
}

export interface AccountSession {
  id: number
  created_at: string
  last_seen_at: string
  expires_at: string
  ip_address: string | null
  user_agent: string | null
  current: boolean
}

export interface AuditEntry {
  id: number
  action: string
  actor_user_id: number | null
  entity_type: string | null
  entity_id: string | null
  details: Record<string, unknown> | null
  ip_address: string | null
  created_at: string
}

export interface InvitationPreview {
  organization_name: string
  role: string
  email: string
  for_you: boolean
  expires_at: string
}

export interface AppNotification {
  id: number
  kind: string
  title: string
  body: string | null
  link: string | null
  read_at: string | null
  created_at: string
}

export interface NotificationList {
  unread: number
  items: AppNotification[]
}

export interface Preferences {
  scoring_weights: Record<string, number>
  risk: { watch_delay_probability: number; act_after_delay_days: number }
  ai: { enabled: boolean; report_model: string | null; agent_model: string | null }
  procurement: { default_payment_days: number }
}

export interface PreferenceOptions {
  scoring_metrics: string[]
  ai_models: string[]
  default_models: { report: string; agent: string }
}

export interface ExchangeRate {
  id: number
  base_currency: string
  quote_currency: string
  rate: string | number
  effective_date: string
  source: string
  created_at: string
}

export interface PlanInfo {
  code: string
  name: string
  description: string
  features: string[]
  limits: Record<string, number | null>
  self_serve: boolean
  available_online: boolean
}

export interface BillingOverview {
  plan: PlanInfo
  usage: Record<string, number>
  period: string
  subscription: {
    plan: string
    status: string
    provider: string
    current_period_end: string | null
    cancel_at_period_end: boolean
    can_manage_online: boolean
  } | null
  plans: PlanInfo[]
  payments_enabled: boolean
}

export interface AIUsageSummary {
  days: number
  by_feature: { feature: string; status: string; requests: number; input_tokens: number; output_tokens: number; avg_latency_ms: number | null }[]
}
