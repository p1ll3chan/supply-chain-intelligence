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
}
