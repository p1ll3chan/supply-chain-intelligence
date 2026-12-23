import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import { PurchaseOrdersSection } from './PurchaseOrdersSection'
import * as client from '../api/client'
import type { PurchaseOrder } from '../api/types'

vi.mock('../api/client')
let permissions = new Set<string>()
vi.mock('../auth/session', () => ({
  useSession: () => ({ can: (p: string) => permissions.has(p) }),
}))

const api = vi.mocked(client.api)

const po = {
  id: 7, po_number: 'PO-000007', component_id: 1, supplier_id: 3, quotation_id: 5, quantity: 10, unit_price: 2,
  total_value: 20, order_date: '2026-12-01', required_inventory_date: '2026-12-30', promised_delivery_date: null,
  status: 'DRAFT', created_at: '2026-12-01', updated_at: null, currency: 'INR', supplier_name: 'Acme',
} as PurchaseOrder

beforeEach(() => {
  vi.clearAllMocks()
  permissions = new Set(['data.view'])
  api.getPurchaseOrders.mockResolvedValue([po])
  api.getComponents.mockResolvedValue([])
})

describe('PurchaseOrdersSection', () => {
  it('lists orders for a viewer without a delete button', async () => {
    render(<PurchaseOrdersSection />)
    expect(await screen.findByText('PO-000007')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Delete' })).not.toBeInTheDocument()
  })

  it('lets a member who creates orders delete a draft', async () => {
    permissions.add('po.create')
    render(<PurchaseOrdersSection />)
    expect(await screen.findByRole('button', { name: 'Delete' })).toBeEnabled()
  })
})
