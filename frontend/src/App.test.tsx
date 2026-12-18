import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import App from './App'
import * as client from './api/client'

vi.mock('./api/client')

const mockGetComponents = vi.mocked(client.api.getComponents)
const mockGetPurchaseOrders = vi.mocked(client.api.getPurchaseOrders)
const mockGetPrediction = vi.mocked(client.api.getPrediction)
const mockGetPredictionHistory = vi.mocked(client.api.getPredictionHistory)
const mockGetInventoryRisk = vi.mocked(client.api.getInventoryRisk)
const mockGetSupplierRanking = vi.mocked(client.api.getSupplierRanking)

beforeEach(() => {
  vi.clearAllMocks()
  // The active tab lives in the URL hash; start every test on the default page
  window.history.replaceState(null, '', '/')
  mockGetComponents.mockResolvedValue([
    { id: 1, component_name: 'MCU-X1', component_category: 'Semiconductor', quantity_required: 1000, unit: 'pcs', required_date: '2024-12-01', created_at: '2024-01-01' },
    { id: 2, component_name: 'Resistor-10K', component_category: 'Passive', quantity_required: 5000, unit: 'pcs', required_date: '2024-12-15', created_at: '2024-01-02' },
  ])
  mockGetPurchaseOrders.mockResolvedValue([
    { id: 1, po_number: 'PO-000001', component_id: 1, supplier_id: 1, quotation_id: 1, quantity: 500, unit_price: 12.5, total_value: 6250, order_date: '2024-06-01', required_inventory_date: '2024-12-01', promised_delivery_date: '2024-11-25', status: 'PLACED', created_at: '2024-06-01', updated_at: null },
  ])
  mockGetPrediction.mockResolvedValue({
    purchase_order_id: 1, po_number: 'PO-000001', predicted_arrival_date: '2024-11-20', predicted_days_remaining: 15, delay_probability: 0.2, risk_level: 'low', is_predicted_late: false, required_inventory_date: '2024-12-01', order_date: '2024-06-01', model_info: {},
  })
  mockGetPredictionHistory.mockResolvedValue([])
  mockGetInventoryRisk.mockResolvedValue({
    purchase_order_id: 1, po_number: 'PO-000001', component_id: 1, component_name: 'MCU-X1', projected_stock_at_arrival: 500, available_stock: 800, days_until_stockout: 40, days_until_arrival: 15, stockout_risk: false, safety_stock_violation: false, production_units_at_risk: 0, is_critical: false, risk_summary: 'LOW: Inventory sufficient.', inventory_profile: { current_stock: 1000, reserved_stock: 200, safety_stock: 100, daily_consumption: 20 },
  })
  vi.mocked(client.api.getBuyers).mockResolvedValue([])
  mockGetSupplierRanking.mockResolvedValue([
    { rank: 1, supplier_id: 1, supplier_name: 'Acme Corp', final_score: 8.5, normalized_scores: { price: 9.0, quality: 8.0 } },
  ])
})

describe('App Dashboard', () => {
  it('renders header and tabs', () => {
    render(<App />)
    expect(screen.getByText('Supply Chain Intelligence System')).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: /components/i })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: /supplier intelligence/i })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: /purchase orders/i })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: /arrival prediction/i })).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: /inventory risk/i })).toBeInTheDocument()
  })

  it('shows components on initial load', async () => {
    render(<App />)
    await waitFor(() => {
      expect(screen.getByRole('cell', { name: 'MCU-X1' })).toBeInTheDocument()
    })
    expect(screen.getByRole('cell', { name: 'Resistor-10K' })).toBeInTheDocument()
  })

  it('keeps the active tab in the URL hash', async () => {
    const user = userEvent.setup()
    render(<App />)
    await user.click(screen.getByRole('tab', { name: /inventory risk/i }))
    expect(window.location.hash).toBe('#risk')
    expect(screen.getByRole('tab', { name: /inventory risk/i })).toHaveAttribute('aria-selected', 'true')
  })

  it('shows loading state', () => {
    mockGetComponents.mockReturnValue(new Promise(() => {}))
    render(<App />)
    expect(screen.getByText('Loading...')).toBeInTheDocument()
  })

  it('shows error state with retry', async () => {
    mockGetComponents.mockRejectedValue(new Error('Network error'))
    render(<App />)
    await waitFor(() => {
      expect(screen.getByText('Network error')).toBeInTheDocument()
    })
    expect(screen.getByRole('button', { name: /retry/i })).toBeInTheDocument()
  })

  it('navigates to Purchase Orders tab', async () => {
    const user = userEvent.setup()
    render(<App />)

    await user.click(screen.getByRole('tab', { name: /purchase orders/i }))
    await waitFor(() => {
      expect(screen.getByText('PO-000001')).toBeInTheDocument()
    })
  })

  it('navigates to Arrival Prediction tab and shows the first PO forecast', async () => {
    const user = userEvent.setup()
    render(<App />)

    await user.click(screen.getByRole('tab', { name: /arrival prediction/i }))

    // The first order is selected automatically
    await waitFor(() => {
      expect(screen.getByRole('option', { name: 'PO-000001 · Placed' })).toBeInTheDocument()
      expect(screen.getByText('15')).toBeInTheDocument()
      expect(screen.getByText('LOW')).toBeInTheDocument()
    })
    expect(mockGetPrediction).toHaveBeenCalledWith(1)
    // Need-by 1 Dec, predicted 20 Nov: 11 days early
    expect(screen.getByText(/11 days before it's needed/)).toBeInTheDocument()
  })

  it('navigates to Inventory Risk tab and shows risk data', async () => {
    const user = userEvent.setup()
    render(<App />)

    await user.click(screen.getByRole('tab', { name: /inventory risk/i }))

    await waitFor(() => {
      expect(screen.getByText('MCU-X1 · PO-000001')).toBeInTheDocument()
      expect(screen.getByText(/Inventory sufficient/)).toBeInTheDocument()
    })
    expect(mockGetInventoryRisk).toHaveBeenCalledWith(1)
    // Stock lasts 40 days, delivery on day 15
    expect(screen.getByText(/Delivery lands with 25 days of stock to spare/)).toBeInTheDocument()
  })

  it('displays backend data consistently across tabs', async () => {
    const user = userEvent.setup()
    render(<App />)

    // Components tab shows component
    await waitFor(() => {
      expect(screen.getByRole('cell', { name: 'MCU-X1' })).toBeInTheDocument()
    })

    // Switch to PO tab - component_id 1 is shown by its name
    await user.click(screen.getByRole('tab', { name: /purchase orders/i }))
    await waitFor(() => {
      expect(screen.getByText('PO-000001')).toBeInTheDocument()
      expect(screen.getByRole('cell', { name: 'MCU-X1' })).toBeInTheDocument()
    })
  })

  it('asks for confirmation before placing an order', async () => {
    const user = userEvent.setup()
    render(<App />)

    await user.click(screen.getByRole('tab', { name: /supplier intelligence/i }))
    const orderButton = await screen.findByRole('button', { name: 'Order from Acme Corp' })
    await user.click(orderButton)

    expect(screen.getByRole('button', { name: 'Confirm order' })).toBeInTheDocument()
    expect(client.api.createPurchaseOrder).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(screen.getByRole('button', { name: 'Order from Acme Corp' })).toBeInTheDocument()
  })
})
