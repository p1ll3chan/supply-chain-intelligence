import { describe, it, expect, vi, beforeEach } from 'vitest'
import { api, authApi } from './client'

const mockFetch = vi.fn()
vi.stubGlobal('fetch', mockFetch)

beforeEach(() => {
  mockFetch.mockReset()
})

function jsonResponse(data: unknown, status = 200) {
  return Promise.resolve({
    ok: status >= 200 && status < 300,
    status,
    statusText: status === 200 ? 'OK' : 'Error',
    json: () => Promise.resolve(data),
  })
}

describe('API Client', () => {
  it('fetches components', async () => {
    const data = [{ id: 1, component_name: 'Test' }]
    mockFetch.mockReturnValue(jsonResponse(data))

    const result = await api.getComponents()
    expect(result).toEqual(data)
    expect(mockFetch).toHaveBeenCalledWith('/api/v1/components', expect.any(Object))
  })

  it('fetches purchase orders', async () => {
    const data = [{ id: 1, po_number: 'PO-001' }]
    mockFetch.mockReturnValue(jsonResponse(data))

    const result = await api.getPurchaseOrders()
    expect(result).toEqual(data)
  })

  it('fetches prediction', async () => {
    const data = { purchase_order_id: 1, risk_level: 'low' }
    mockFetch.mockReturnValue(jsonResponse(data))

    const result = await api.getPrediction(1)
    expect(result).toEqual(data)
    expect(mockFetch).toHaveBeenCalledWith('/api/v1/ml/purchase-orders/1/prediction', expect.any(Object))
  })

  it('fetches inventory risk', async () => {
    const data = { purchase_order_id: 1, stockout_risk: false }
    mockFetch.mockReturnValue(jsonResponse(data))

    const result = await api.getInventoryRisk(1)
    expect(result).toEqual(data)
    expect(mockFetch).toHaveBeenCalledWith('/api/v1/purchase-orders/1/inventory-risk', expect.any(Object))
  })

  it('throws on non-OK response', async () => {
    mockFetch.mockReturnValue(jsonResponse({ detail: 'Not found' }, 404))

    await expect(api.getComponents()).rejects.toThrow('Not found')
  })

  it('throws with status text on non-OK without detail', async () => {
    mockFetch.mockReturnValue({
      ok: false,
      status: 500,
      statusText: 'Internal Server Error',
      json: () => Promise.reject(new Error('bad')),
    })

    await expect(api.getComponents()).rejects.toThrow()
  })

  it('sends cookies and echoes the CSRF cookie on writes, not on reads', async () => {
    document.cookie = 'sci_csrf=csrf123; path=/'
    mockFetch.mockReturnValue(jsonResponse({}))
    await api.getComponents()
    const [, readInit] = mockFetch.mock.calls[0]
    expect(readInit.credentials).toBe('same-origin')
    expect(readInit.headers['X-CSRF-Token']).toBeUndefined()
    await api.updatePOStatus(1, 'APPROVED')
    const [, writeInit] = mockFetch.mock.calls[1]
    expect(writeInit.method).toBe('PATCH')
    expect(writeInit.headers['X-CSRF-Token']).toBe('csrf123')
    document.cookie = 'sci_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT; path=/'
  })

  it('announces an expired session on 401 and keeps the status on errors', async () => {
    const expired = vi.fn()
    window.addEventListener('sci:session-expired', expired)
    mockFetch.mockReturnValue(jsonResponse({ detail: 'Sign in to continue.' }, 401))
    await expect(api.getComponents()).rejects.toMatchObject({ status: 401, message: 'Sign in to continue.' })
    expect(expired).toHaveBeenCalledTimes(1)
    mockFetch.mockReturnValue(jsonResponse({ detail: 'Your role does not allow this.' }, 403))
    await expect(api.getComponents()).rejects.toMatchObject({ status: 403 })
    expect(expired).toHaveBeenCalledTimes(1)
    window.removeEventListener('sci:session-expired', expired)
  })

  it('shows the reasons when the API explains a refusal', async () => {
    mockFetch.mockReturnValue(jsonResponse(
      { detail: { message: 'Choose a stronger password.', problems: ["Don't include your email address."] } }, 422))
    await expect(authApi.register('erin@example.com', 'erin-erin-erin', 'Erin')).rejects.toThrow(
      "Choose a stronger password. Don't include your email address.")
  })

  it('shows validation messages without the framework prefix', async () => {
    mockFetch.mockReturnValue(jsonResponse({ detail: [{ msg: 'Value error, Scoring weights must add up to 100.' }] }, 422))
    await expect(authApi.preferences()).rejects.toThrow(/^Scoring weights must add up to 100\.$/)
  })
})
