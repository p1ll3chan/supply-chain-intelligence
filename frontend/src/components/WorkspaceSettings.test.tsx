import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import * as client from '../api/client'
import type { BillingOverview, PlanInfo, Preferences } from '../api/types'
import { PlanCard, PreferencesCard } from './WorkspaceSettings'

vi.mock('../api/client')
let permissions = new Set<string>()
vi.mock('../auth/session', () => ({
  useSession: () => ({
    state: { status: 'signed-in', org: { default_currency: 'INR' } },
    can: (p: string) => permissions.has(p),
    refresh: vi.fn(async () => undefined),
  }),
}))

const auth = vi.mocked(client.authApi)

const plan = (code: string, over: Partial<PlanInfo> = {}): PlanInfo => ({
  code, name: code[0].toUpperCase() + code.slice(1), description: `${code} plan`, features: ['supplier_scoring'],
  limits: { members: 3, suppliers: 50, ai_requests_per_month: 0, predictions_per_month: null }, self_serve: true,
  available_online: false, ...over,
})

function overview(over: Partial<BillingOverview> = {}): BillingOverview {
  return {
    plan: plan('starter'), usage: { members: 3, suppliers: 12, ai_requests_per_month: 0 }, period: '2026-12',
    subscription: null, plans: [plan('starter'), plan('professional', { available_online: true })],
    payments_enabled: false, ...over,
  }
}

beforeEach(() => {
  vi.resetAllMocks()
  permissions = new Set(['org.view'])
  auth.aiUsage.mockResolvedValue({ days: 30, by_feature: [] })
})

describe('PlanCard', () => {
  it('shows usage against limits and says when online payment is not set up', async () => {
    auth.billing.mockResolvedValue(overview())
    render(<PlanCard />)
    expect(await screen.findByText('3 of 3')).toBeInTheDocument()
    expect(screen.getByText('12 of 50')).toBeInTheDocument()
    expect(screen.getByText('Not included')).toBeInTheDocument()     // AI on starter
    expect(screen.getByText(/aren't set up on this platform yet/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Switch to/ })).not.toBeInTheDocument()
  })

  it('lets the owner start checkout on the provider page', async () => {
    permissions.add('org.billing')
    auth.billing.mockResolvedValue(overview({ payments_enabled: true }))
    auth.checkout.mockRejectedValue(new Error('The payment provider refused the request (400): No such price'))
    render(<PlanCard />)
    await userEvent.click(await screen.findByRole('button', { name: 'Switch to Professional' }))
    expect(auth.checkout).toHaveBeenCalledWith('professional')
    expect(await screen.findByRole('alert')).toHaveTextContent('No such price')
  })

  it('tells members without billing rights who can change the plan', async () => {
    auth.billing.mockResolvedValue(overview({ payments_enabled: true }))
    render(<PlanCard />)
    expect(await screen.findByText('Only the workspace owner can change the plan.')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Switch to/ })).not.toBeInTheDocument()
  })
})

describe('PreferencesCard', () => {
  const prefs: Preferences = {
    scoring_weights: { price: 30, lead_time_days: 20, quality_score: 25, financial_stability_score: 15, moq: 10 },
    risk: { watch_delay_probability: 0.6, act_after_delay_days: 0 },
    ai: { enabled: true, report_model: null, agent_model: null },
    procurement: { default_payment_days: 45 },
  }
  const options = {
    scoring_metrics: ['price', 'lead_time_days', 'quality_score', 'financial_stability_score', 'moq'],
    ai_models: ['a/model', 'b/model'], default_models: { report: 'a/model', agent: 'a/model' },
  }

  it('is read-only without org.manage', async () => {
    auth.preferences.mockResolvedValue(prefs)
    auth.preferenceOptions.mockResolvedValue(options)
    render(<PreferencesCard />)
    expect(await screen.findByLabelText('Price')).toBeDisabled()
    expect(screen.queryByRole('button', { name: 'Save preferences' })).not.toBeInTheDocument()
  })

  it('shows the running total and saves the weights', async () => {
    permissions.add('org.manage')
    auth.preferences.mockResolvedValue(prefs)
    auth.preferenceOptions.mockResolvedValue(options)
    auth.updatePreferences.mockImplementation(async (p) => p)
    render(<PreferencesCard />)
    const price = await screen.findByLabelText('Price')
    await userEvent.clear(price)
    await userEvent.type(price, '40')
    expect(screen.getByText('Total: 110%')).toHaveClass('form-error')
    await userEvent.clear(screen.getByLabelText('MOQ'))               // 0 drops the metric
    expect(screen.getByText('Total: 100%')).not.toHaveClass('form-error')
    await userEvent.click(screen.getByRole('button', { name: 'Save preferences' }))
    await waitFor(() => expect(auth.updatePreferences).toHaveBeenCalled())
    expect(auth.updatePreferences.mock.calls[0][0].scoring_weights).toEqual(
      { price: 40, lead_time_days: 20, quality_score: 25, financial_stability_score: 15 })
    expect(await screen.findByRole('status')).toHaveTextContent('Saved.')
  })
})
