import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import { SupplierIntelligence } from './SupplierIntelligence'
import * as client from '../api/client'
import type { Component } from '../api/types'

vi.mock('../api/client')
// The assistant has its own tests, permission cases included
vi.mock('./OrderAssistant', () => ({ OrderAssistant: () => null }))
let permissions = new Set<string>()
vi.mock('../auth/session', () => ({
  useSession: () => ({ can: (p: string) => permissions.has(p) }),
}))

const api = vi.mocked(client.api)

const component: Component = {
  id: 1, component_name: 'Cotton Fabric', component_category: 'Textiles', quantity_required: 5000,
  unit: 'metre', required_date: '2026-12-30', created_at: '2026-12-01',
}

beforeEach(() => {
  vi.clearAllMocks()
  permissions = new Set(['data.view'])
  api.getComponents.mockResolvedValue([component])
  api.getSupplierRanking.mockResolvedValue([
    { rank: 1, supplier_id: 3, supplier_name: 'Demo Fabrics', final_score: 82, normalized_scores: { cost: 80 } },
  ])
})

describe('SupplierIntelligence', () => {
  it('shows a viewer the ranking but neither ordering nor AI questions', async () => {
    render(<SupplierIntelligence />)
    expect(await screen.findByText(/Owners, admins and procurement managers can place orders/)).toBeInTheDocument()
    expect(screen.getAllByText('Demo Fabrics').length).toBeGreaterThan(0)
    expect(screen.queryByRole('button', { name: /Order from/ })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Ask' })).not.toBeInTheDocument()
    expect(screen.getByText(/can't ask the AI about suppliers/)).toBeInTheDocument()
  })

  it('offers ordering and questions to a procurement manager', async () => {
    permissions = new Set(['data.view', 'po.create', 'po.approve', 'ai.use'])
    render(<SupplierIntelligence />)
    expect(await screen.findByRole('button', { name: 'Order from Demo Fabrics' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Ask' })).toBeInTheDocument()
  })
})
