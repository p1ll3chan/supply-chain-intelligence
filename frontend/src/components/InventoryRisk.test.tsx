import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import * as client from '../api/client'
import type { InventoryRiskResponse, PurchaseOrder } from '../api/types'
import { InventoryRisk } from './InventoryRisk'

vi.mock('../api/client', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api/client')>()
  const mocked = Object.fromEntries(Object.keys(real.api).map((k) => [k, vi.fn()]))
  return { ...real, api: mocked }
})
let permissions = new Set<string>()
vi.mock('../auth/session', () => ({
  useSession: () => ({ state: { status: 'signed-in' }, can: (p: string) => permissions.has(p) }),
}))

const api = vi.mocked(client.api)
const po = { id: 5, po_number: 'PO-000005', component_id: 9 } as PurchaseOrder
const noProfile = () => new client.ApiError('No inventory profile found for component 9.', 404)
const risk = {
  purchase_order_id: 5, po_number: 'PO-000005', component_name: 'Cotton Fabric', is_critical: false,
  stockout_risk: false, safety_stock_violation: false, days_until_stockout: 20, days_until_arrival: 10,
  available_stock: 2500, projected_stock_at_arrival: 1300, production_units_at_risk: 0,
  risk_summary: 'Enough stock.', inventory_profile: { current_stock: 3000, reserved_stock: 500, safety_stock: 800, daily_consumption: 120 },
} as unknown as InventoryRiskResponse

beforeEach(() => {
  vi.resetAllMocks()
  api.getPurchaseOrders.mockResolvedValue([po])
})

describe('Inventory risk without stock levels', () => {
  it('asks for stock levels, saves them and shows the forecast', async () => {
    permissions = new Set(['inventory.manage'])
    api.getInventoryRisk.mockRejectedValueOnce(noProfile()).mockResolvedValue(risk)
    api.getStockLevels.mockRejectedValue(noProfile())
    api.setStockLevels.mockResolvedValue(risk.inventory_profile)
    render(<InventoryRisk />)

    await userEvent.type(await screen.findByLabelText('Current stock'), '3000')
    await userEvent.type(screen.getByLabelText('Daily use'), '120')
    expect(screen.queryByRole('alert')).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Save stock levels' }))

    expect(api.setStockLevels).toHaveBeenCalledWith(9, { current_stock: 3000, reserved_stock: 0, safety_stock: 0, daily_consumption: 120 })
    expect(await screen.findByTestId('risk-result')).toBeInTheDocument()
  })

  it('tells people without inventory rights who can add them', async () => {
    permissions = new Set(['po.view'])
    api.getInventoryRisk.mockRejectedValue(noProfile())
    api.getStockLevels.mockRejectedValue(noProfile())
    render(<InventoryRisk />)
    expect(await screen.findByText(/Someone with inventory rights can add them/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Save stock levels' })).not.toBeInTheDocument()
  })

  it('shows stock levels read-only to people who can only view them', async () => {
    permissions = new Set(['po.view'])
    api.getInventoryRisk.mockResolvedValue(risk)
    api.getStockLevels.mockResolvedValue(risk.inventory_profile)
    render(<InventoryRisk />)
    await waitFor(() => expect(screen.getByLabelText('Current stock')).toHaveValue(3000))
    expect(screen.getByLabelText('Current stock')).toBeDisabled()
    expect(screen.queryByRole('button', { name: 'Save stock levels' })).not.toBeInTheDocument()
  })
})
