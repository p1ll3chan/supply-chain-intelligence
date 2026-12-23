import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { OrderAssistant } from './OrderAssistant'
import * as client from '../api/client'
import type { AgentRun, Component, PurchaseOrder, SupplierMessage } from '../api/types'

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

function run(over: Partial<AgentRun>): AgentRun {
  return { id: 1, goal: '', mode: 'playbook', status: 'completed', context: null, steps: [], summary: 'ok',
    created_at: '', finished_at: '', ...over }
}

const po = { id: 7, po_number: 'PO-000007', total_value: 725000, supplier_id: 3 } as PurchaseOrder
const draft: SupplierMessage = { id: 11, supplier_id: 3, direction: 'OUTBOUND', channel: 'EMAIL', status: 'DRAFT',
  subject: 'Purchase order PO-000007', body: 'Please find attached purchase order PO-000007',
  purchase_order_id: 7, document_id: 21, created_at: '', sent_at: null }

beforeEach(() => {
  vi.clearAllMocks()
  permissions = new Set(['data.view', 'ai.use', 'po.create', 'po.approve', 'messages.send'])
  api.getBuyers.mockResolvedValue([{ id: 1, name: 'Asha', company_name: 'Asha Garments', delivery_city: 'Bengaluru',
    delivery_address: null, delivery_latitude: null, delivery_longitude: null }])
  api.runAgent.mockImplementation(async (goal) =>
    goal.startsWith('Find')
      ? run({ id: 1, steps: [
          { tool: 'fallback', arguments: {}, ok: true, result: { note: 'AI model unavailable (provider account is out of credits); used the built-in playbook.' } },
          { tool: 'discover_suppliers', arguments: {}, ok: true, result: { suppliers_found: 6, provider_errors: [] } },
          { tool: 'recommend_suppliers', arguments: {}, ok: true, result: { excluded: [], recommendations: [
            { rank: 1, supplier_id: 3, supplier_name: 'Demo Fabrics Tiruppur', final_score: 82, explanation: 'closest, OEKO-TEX', risk_flags: [], has_quotation: true },
            { rank: 2, supplier_id: 4, supplier_name: 'Noyyal Cotton Mills', final_score: 71, explanation: 'cheaper', risk_flags: ['strike'], has_quotation: true },
          ] } },
        ] })
      : run({ id: 2, steps: [{ tool: 'draft_document', arguments: {}, ok: true, result: { title: 'Purchase Order', document_id: 21 } }] }),
  )
  api.getQuotationForSupplier.mockResolvedValue({ quotation_id: 5, price: 145 } as any)
  api.createPurchaseOrder.mockResolvedValue(po)
  api.updatePOStatus.mockResolvedValue(po)
  api.getMessagesForPo.mockResolvedValue([draft])
  api.getDocument.mockResolvedValue({ id: 21, doc_type: 'PURCHASE_ORDER', status: 'DRAFT', title: 'Purchase Order PO-000007', content: 'PO text' })
  api.approveMessage.mockResolvedValue({ ...draft, status: 'APPROVED' })
  api.sendMessage.mockResolvedValue({ ...draft, status: 'SENT', sent_at: new Date().toISOString() })
})

describe('OrderAssistant', () => {
  it('searches, suggests, orders and sends only after approval', async () => {
    const user = userEvent.setup()
    const onChoose = vi.fn()
    render(<OrderAssistant component={component} onChooseSupplier={onChoose} />)

    expect(await screen.findByText(/Buying for Asha Garments/)).toBeInTheDocument()
    await user.click(screen.getByRole('button', { name: 'Find suppliers' }))

    // Suggestion with evidence, and the fallback is visible rather than hidden
    expect(await screen.findByText('Suggested')).toBeInTheDocument()
    expect(screen.getByText(/out of credits/)).toBeInTheDocument()
    expect(screen.getByText('strike')).toBeInTheDocument()

    await user.click(screen.getAllByRole('button', { name: 'Choose' })[0])
    expect(onChoose).toHaveBeenCalledWith(3)

    await user.click(await screen.findByRole('button', { name: 'Place order with agent' }))
    expect(api.createPurchaseOrder).not.toHaveBeenCalled()      // confirmation first
    await user.click(screen.getByRole('button', { name: 'Confirm order' }))

    expect(await screen.findByText('Purchase order PO-000007')).toBeInTheDocument()
    expect(screen.getByText('Draft, needs approval')).toBeInTheDocument()
    expect(api.sendMessage).not.toHaveBeenCalled()

    await user.click(screen.getByRole('button', { name: 'Approve & send email' }))
    await waitFor(() => expect(api.sendMessage).toHaveBeenCalledWith(11))
    expect(api.approveMessage).toHaveBeenCalledWith(11)
    expect(await screen.findByText(/was not delivered/)).toBeInTheDocument()
  })

  it('will not choose a supplier without a quote', async () => {
    const user = userEvent.setup()
    api.runAgent.mockResolvedValue(run({ steps: [{ tool: 'recommend_suppliers', arguments: {}, ok: true, result: {
      excluded: [], recommendations: [{ rank: 1, supplier_id: 9, supplier_name: 'New Co', final_score: 90,
        explanation: 'good', risk_flags: [], has_quotation: false }] } }] }))
    render(<OrderAssistant component={component} onChooseSupplier={vi.fn()} />)
    await user.click(await screen.findByRole('button', { name: 'Find suppliers' }))
    expect(await screen.findByRole('button', { name: 'Choose' })).toBeDisabled()
    expect(screen.getByText('No quote yet')).toBeInTheDocument()
  })

  it('tells a viewer who can run the assistant instead of offering it', async () => {
    permissions = new Set(['data.view'])
    render(<OrderAssistant component={component} onChooseSupplier={vi.fn()} />)
    expect(await screen.findByText(/procurement staff can run the Order Assistant/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Find suppliers' })).not.toBeInTheDocument()
  })

  it('lets a procurement officer search but not place an order it cannot approve', async () => {
    permissions = new Set(['data.view', 'ai.use', 'po.create'])
    const user = userEvent.setup()
    render(<OrderAssistant component={component} onChooseSupplier={vi.fn()} />)
    await user.click(await screen.findByRole('button', { name: 'Find suppliers' }))
    await user.click((await screen.findAllByRole('button', { name: 'Choose' }))[0])
    expect(await screen.findByText(/procurement managers can place and approve orders/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Place order with agent' })).not.toBeInTheDocument()
  })
})
