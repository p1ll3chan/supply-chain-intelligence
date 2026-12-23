import { describe, it, expect, vi, beforeEach } from 'vitest'
import { act, render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import App from '../App'
import * as client from '../api/client'
import type { CurrentOrganization, Me } from '../api/types'

// Keep the real ApiError (callers check .status); mock every API call.
vi.mock('../api/client', async (importOriginal) => {
  const real = await importOriginal<typeof import('../api/client')>()
  const mockAll = <T extends object>(o: T) =>
    Object.fromEntries(Object.keys(o).map((k) => [k, vi.fn()])) as unknown as T
  return { ...real, api: mockAll(real.api), authApi: mockAll(real.authApi) }
})

const auth = vi.mocked(client.authApi)
const api = vi.mocked(client.api)

const user = { id: 7, email: 'priya@example.com', full_name: 'Priya Nair', email_verified: true, created_at: '2026-01-01' }
const meWithOrg: Me = {
  user,
  memberships: [
    { organization_id: 1, organization_name: 'Asha Garments', organization_slug: 'asha', role: 'VIEWER', organization_status: 'active' },
    { organization_id: 2, organization_name: 'Kaveri Textiles', organization_slug: 'kaveri', role: 'OWNER', organization_status: 'active' },
  ],
  active_organization_id: 1,
}
const org = (over: Partial<CurrentOrganization> = {}): CurrentOrganization => ({
  id: 1, name: 'Asha Garments', slug: 'asha', country: 'IN', default_currency: 'INR', timezone: 'Asia/Kolkata',
  measurement_system: 'metric', tax_jurisdiction: null, plan: 'free', status: 'active', created_at: '2026-01-01',
  updated_at: '2026-01-01', role: 'VIEWER', permissions: ['data.view', 'org.view', 'members.view'], ...over,
})
const signedOut = () => auth.me.mockRejectedValue(new client.ApiError('Sign in to continue.', 401))

beforeEach(() => {
  vi.clearAllMocks()
  window.history.replaceState(null, '', '/')
  api.getComponents.mockResolvedValue([])
  api.getBuyers.mockResolvedValue([])
  auth.members.mockResolvedValue([])
  auth.invitations.mockResolvedValue([])
  auth.notifications.mockResolvedValue({ unread: 0, items: [] })
})

describe('signing in', () => {
  it('shows the sign-in screen when there is no session', async () => {
    signedOut()
    render(<App />)
    expect(await screen.findByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
    expect(screen.queryByRole('tablist')).not.toBeInTheDocument()
    expect(api.getComponents).not.toHaveBeenCalled()
  })

  it('opens the workspace after a successful sign-in', async () => {
    signedOut()
    auth.login.mockResolvedValue(meWithOrg)
    auth.currentOrganization.mockResolvedValue(org())
    const u = userEvent.setup()
    render(<App />)
    await u.type(await screen.findByLabelText('Work email'), ' priya@example.com ')
    await u.type(screen.getByLabelText('Password'), 'correct horse battery staple')
    await u.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(auth.login).toHaveBeenCalledWith('priya@example.com', 'correct horse battery staple')
    expect(await screen.findByRole('tablist', { name: 'Sections' })).toBeInTheDocument()
    expect(screen.getByText('Viewer')).toBeInTheDocument()
  })

  it('shows the server error and offers to resend confirmation for unverified accounts', async () => {
    signedOut()
    auth.login.mockRejectedValue(new client.ApiError('Confirm your email address first.', 403))
    auth.resendVerification.mockResolvedValue({ message: 'Check your email.' })
    const u = userEvent.setup()
    render(<App />)
    await u.type(await screen.findByLabelText('Work email'), 'priya@example.com')
    await u.type(screen.getByLabelText('Password'), 'whatever-password')
    await u.click(screen.getByRole('button', { name: 'Sign in' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Confirm your email address first.')
    await u.click(screen.getByRole('button', { name: 'Send the confirmation link again' }))
    expect(auth.resendVerification).toHaveBeenCalledWith('priya@example.com')
    expect(await screen.findByRole('status')).toHaveTextContent('Check your email.')
  })

  it('returns to sign-in with a notice when the session expires', async () => {
    auth.me.mockResolvedValue(meWithOrg)
    auth.currentOrganization.mockResolvedValue(org())
    render(<App />)
    await screen.findByRole('tablist', { name: 'Sections' })
    act(() => { window.dispatchEvent(new Event(client.SESSION_EXPIRED_EVENT)) })
    expect(await screen.findByText(/Your session has ended/)).toBeInTheDocument()
    expect(screen.getByRole('heading', { name: 'Sign in' })).toBeInTheDocument()
  })
})

describe('registration and email links', () => {
  it('registers and asks the person to check their email', async () => {
    signedOut()
    auth.register.mockResolvedValue({ message: 'Check your email to continue.' })
    window.history.replaceState(null, '', '/#register')
    const u = userEvent.setup()
    render(<App />)
    await u.type(await screen.findByLabelText('Full name'), 'Priya Nair')
    await u.type(screen.getByLabelText('Work email'), 'priya@example.com')
    await u.type(screen.getByLabelText('Password'), 'a long enough password')
    await u.click(screen.getByRole('button', { name: 'Create account' }))
    expect(auth.register).toHaveBeenCalledWith('priya@example.com', 'a long enough password', 'Priya Nair')
    expect(await screen.findByRole('heading', { name: 'Check your email' })).toBeInTheDocument()
  })

  it('confirms the email link exactly once (tokens are single-use)', async () => {
    signedOut()
    auth.verifyEmail.mockResolvedValue({ message: 'Email confirmed. You can sign in now.' })
    window.history.replaceState(null, '', '/#verify-email?token=tok_abcdefghijkl')
    render(<App />)
    expect(await screen.findByText('Email confirmed. You can sign in now.')).toBeInTheDocument()
    expect(auth.verifyEmail).toHaveBeenCalledTimes(1)
    expect(auth.verifyEmail).toHaveBeenCalledWith('tok_abcdefghijkl')
  })

  it('refuses mismatched passwords on reset before calling the server', async () => {
    signedOut()
    window.history.replaceState(null, '', '/#reset-password?token=tok_abcdefghijkl')
    const u = userEvent.setup()
    render(<App />)
    await u.type(await screen.findByLabelText('New password'), 'first long password')
    await u.type(screen.getByLabelText('Repeat new password'), 'second long password')
    await u.click(screen.getByRole('button', { name: 'Save new password' }))
    expect(screen.getByRole('alert')).toHaveTextContent("don't match")
    expect(auth.resetPassword).not.toHaveBeenCalled()
  })
})

describe('organizations', () => {
  it('asks a new account to create its workspace', async () => {
    auth.me.mockResolvedValueOnce({ user, memberships: [], active_organization_id: null })
    auth.createOrganization.mockResolvedValue(org({ role: 'OWNER' }))
    const u = userEvent.setup()
    render(<App />)
    await u.type(await screen.findByLabelText('Company name'), 'Priya Fabrics')
    auth.me.mockResolvedValue({ ...meWithOrg, memberships: [meWithOrg.memberships[1]], active_organization_id: 2 })
    auth.currentOrganization.mockResolvedValue(org({ id: 2, name: 'Priya Fabrics', role: 'OWNER' }))
    await u.click(screen.getByRole('button', { name: 'Create workspace' }))
    expect(auth.createOrganization).toHaveBeenCalledWith(expect.objectContaining({ name: 'Priya Fabrics' }))
    expect(await screen.findByRole('tablist', { name: 'Sections' })).toBeInTheDocument()
  })

  it('switches workspace and reloads data for the new organization', async () => {
    auth.me.mockResolvedValue(meWithOrg)
    auth.currentOrganization.mockResolvedValue(org())
    auth.switchOrganization.mockResolvedValue({ ...meWithOrg, active_organization_id: 2 })
    const u = userEvent.setup()
    render(<App />)
    const switcher = await screen.findByLabelText('Workspace')
    await waitFor(() => expect(api.getComponents).toHaveBeenCalledTimes(1))
    auth.currentOrganization.mockResolvedValue(org({ id: 2, name: 'Kaveri Textiles', role: 'OWNER' }))
    await u.selectOptions(switcher, '2')
    expect(auth.switchOrganization).toHaveBeenCalledWith(2)
    await waitFor(() => expect(screen.getByText('Owner')).toBeInTheDocument())
    await waitFor(() => expect(api.getComponents).toHaveBeenCalledTimes(2))
  })

  it('hides invitations and role changes from members without members.manage', async () => {
    auth.me.mockResolvedValue(meWithOrg)
    auth.currentOrganization.mockResolvedValue(org())
    auth.members.mockResolvedValue([
      { membership_id: 1, user_id: 7, email: 'priya@example.com', full_name: 'Priya Nair', role: 'VIEWER', joined_at: '2026-01-01' },
      { membership_id: 2, user_id: 8, email: 'asha@example.com', full_name: 'Asha Rao', role: 'OWNER', joined_at: '2026-01-01' },
    ])
    window.history.replaceState(null, '', '/#team')
    render(<App />)
    expect(await screen.findByText('asha@example.com')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Send invitation' })).not.toBeInTheDocument()
    expect(screen.queryByRole('combobox', { name: /Role for/ })).not.toBeInTheDocument()
    expect(auth.invitations).not.toHaveBeenCalled()
  })

  it('lets an admin invite but not hand out the owner role', async () => {
    auth.me.mockResolvedValue(meWithOrg)
    auth.currentOrganization.mockResolvedValue(org({ role: 'ADMIN', permissions: ['data.view', 'members.view', 'members.manage'] }))
    auth.invite.mockResolvedValue({ id: 1, email: 'new@example.com', role: 'VIEWER', expires_at: '2026-02-01', created_at: '2026-01-25' })
    window.history.replaceState(null, '', '/#team')
    const u = userEvent.setup()
    render(<App />)
    await u.type(await screen.findByLabelText('Email'), 'new@example.com')
    const role = screen.getByLabelText('Role')
    expect(Array.from((role as HTMLSelectElement).options).map((o) => o.value)).not.toContain('OWNER')
    await u.selectOptions(role, 'VIEWER')
    await u.click(screen.getByRole('button', { name: 'Send invitation' }))
    expect(auth.invite).toHaveBeenCalledWith('new@example.com', 'VIEWER')
    expect(await screen.findByText('Invitation sent to new@example.com.')).toBeInTheDocument()
  })
})

describe('invitations', () => {
  it('names the organization and role before accepting', async () => {
    auth.me.mockResolvedValue(meWithOrg)
    auth.currentOrganization.mockResolvedValue(org())
    auth.previewInvitation.mockResolvedValue({ organization_name: 'Kaveri Textiles', role: 'LOGISTICS_MANAGER', email: user.email, for_you: true, expires_at: '2027-01-01' })
    auth.acceptInvitation.mockResolvedValue(org({ id: 2, name: 'Kaveri Textiles' }))
    window.history.replaceState(null, '', '/#accept-invitation?token=tok_abcdefghijkl')
    const u = userEvent.setup()
    render(<App />)
    expect(await screen.findByRole('heading', { name: 'Join Kaveri Textiles' })).toBeInTheDocument()
    expect(screen.getByText('Logistics manager')).toBeInTheDocument()
    await u.click(screen.getByRole('button', { name: 'Accept invitation' }))
    expect(auth.acceptInvitation).toHaveBeenCalledWith('tok_abcdefghijkl')
  })

  it('blocks accepting an invitation meant for another address', async () => {
    auth.me.mockResolvedValue(meWithOrg)
    auth.currentOrganization.mockResolvedValue(org())
    auth.previewInvitation.mockResolvedValue({ organization_name: 'Kaveri Textiles', role: 'VIEWER', email: 'someone@example.com', for_you: false, expires_at: '2027-01-01' })
    window.history.replaceState(null, '', '/#accept-invitation?token=tok_abcdefghijkl')
    render(<App />)
    expect(await screen.findByRole('alert')).toHaveTextContent('sent to someone@example.com')
    expect(screen.getByRole('button', { name: 'Accept invitation' })).toBeDisabled()
  })
})

describe('notifications', () => {
  it('shows the unread count and opens a notice, marking it read', async () => {
    auth.me.mockResolvedValue(meWithOrg)
    auth.currentOrganization.mockResolvedValue(org())
    auth.notifications.mockResolvedValue({ unread: 1, items: [
      { id: 5, kind: 'po.needs_approval', title: 'PO-000007 needs approval', body: 'Kaveri: 100 × Gear', link: '#orders', read_at: null, created_at: new Date().toISOString() },
    ] })
    auth.markNotificationRead.mockResolvedValue({} as never)
    api.getPurchaseOrders.mockResolvedValue([])
    const u = userEvent.setup()
    render(<App />)
    expect(await screen.findByLabelText('1 unread')).toBeInTheDocument()
    await u.click(screen.getByRole('button', { name: /Notifications/ }))
    await u.click(screen.getByRole('button', { name: /PO-000007 needs approval/ }))
    expect(auth.markNotificationRead).toHaveBeenCalledWith(5)
    expect(window.location.hash).toBe('#orders')
  })
})

describe('time zone names', () => {
  it('uses the current name when the browser reports an old one', async () => {
    const { browserDefaults, currentZoneName } = await import('./OrganizationForm')
    expect(currentZoneName('Asia/Calcutta')).toBe('Asia/Kolkata')
    expect(currentZoneName('Europe/Berlin')).toBe('Europe/Berlin')
    const spy = vi.spyOn(Intl.DateTimeFormat.prototype, 'resolvedOptions').mockReturnValue(
      { timeZone: 'Asia/Calcutta' } as Intl.ResolvedDateTimeFormatOptions)
    expect(browserDefaults().timezone).toBe('Asia/Kolkata')
    spy.mockRestore()
  })
})
