import { describe, it, expect, vi, beforeEach } from 'vitest'
import { api } from './client'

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
})
