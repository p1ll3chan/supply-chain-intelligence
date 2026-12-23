import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen } from '@testing-library/react'
import { ComponentsSection } from './ComponentsSection'
import * as client from '../api/client'
import type { Component } from '../api/types'

vi.mock('../api/client')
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
})

describe('ComponentsSection', () => {
  it('shows a viewer the BOM but no import, and says who can import into an empty one', async () => {
    api.getComponents.mockResolvedValue([])
    render(<ComponentsSection />)
    expect(await screen.findByText('No components yet')).toBeInTheDocument()
    expect(screen.getByText(/inventory managers can import the bill of materials/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Import Excel/ })).not.toBeInTheDocument()
  })

  it('offers import to a member with BOM rights', async () => {
    permissions.add('bom.manage')
    api.getComponents.mockResolvedValue([component])
    render(<ComponentsSection />)
    expect(await screen.findByRole('cell', { name: 'Cotton Fabric' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: /Import Excel/ })).toBeInTheDocument()
  })
})
