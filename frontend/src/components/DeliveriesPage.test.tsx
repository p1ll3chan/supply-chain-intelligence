import { describe, it, expect, vi, beforeEach } from 'vitest'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { DeliveriesPage } from './DeliveriesPage'
import * as client from '../api/client'
import type { Delivery, FleetbaseStatus } from '../api/types'

vi.mock('../api/client')
let permissions = new Set<string>()
vi.mock('../auth/session', () => ({
  useSession: () => ({ can: (p: string) => permissions.has(p) }),
}))
// Leaflet needs real layout; the map itself is exercised in the browser, not in jsdom
vi.mock('./DeliveryMap', () => ({ DeliveryMap: () => <div data-testid="map" /> }))

const api = vi.mocked(client.api)

const status: FleetbaseStatus = {
  configured: true,
  api_url: 'http://fleetbase.test',
  console_url: null,
  webhook_signing: false,
  autosync: { running: true, interval_seconds: 20, last_run_at: null, last_synced: 0, last_error: null },
  fail_reasons: { not_home: 'Nobody to receive it' },
  fail_outcomes: { try_later: 'Try again later today' },
}

function delivery(over: Partial<Delivery> = {}): Delivery {
  return {
    purchase_order_id: 1, po_number: 'PO-000001', po_status: 'IN_PROGRESS', component_name: 'MCU-X1',
    quantity: 500, unit: 'pcs', supplier_id: 1, supplier_name: 'Acme', supplier_location: null,
    supplier_latitude: null, supplier_longitude: null, required_by: '2026-12-30T00:00:00',
    shipment_id: 1, provider: 'fleetbase', fleetbase_order_id: 'order_1', fleetbase_status: 'dispatched',
    tracking_number: 'TRK1', driver: { id: 'driver_1', name: 'Ravi' }, synced_at: null,
    tracking: {
      shipment_id: 1, purchase_order_id: 1, status: 'IN_TRANSIT', mode: 'ROAD', carrier: 'Fleetbase',
      vehicle_number: null, origin: { name: 'Airport cargo', latitude: 13.19, longitude: 77.7 },
      destination: { name: 'Warehouse', latitude: 13.02, longitude: 77.52 },
      current_position: { latitude: 13.1, longitude: 77.6, recorded_at: new Date().toISOString() },
      total_distance_km: 36, remaining_distance_km: 12, progress_pct: 66.7, pace_km_per_day: 350,
      eta: new Date().toISOString(), required_inventory_date: '2026-12-30T00:00:00', slack_days: 3,
      on_track: true, path: [],
    },
    ...over,
  }
}

beforeEach(() => {
  vi.clearAllMocks()
  permissions = new Set(['data.view', 'logistics.manage'])
  api.getFleetbaseStatus.mockResolvedValue(status)
  api.getDrivers.mockResolvedValue([])
  api.getDeliveries.mockResolvedValue({
    deliveries: [delivery()],
    ready_to_ship: [{ ...delivery(), purchase_order_id: 2, po_number: 'PO-000002', po_status: 'PLACED' }],
  })
})

describe('DeliveriesPage', () => {
  it('lists deliveries with live-sync status and counts', async () => {
    render(<DeliveriesPage />)
    expect(await screen.findByText('PO-000001')).toBeInTheDocument()
    expect(screen.getByText(/Live · syncing every 20s/)).toBeInTheDocument()
    expect(screen.getByRole('tab', { name: 'Ready to ship (1)' })).toBeInTheDocument()
    expect(screen.getByText('Ravi')).toBeInTheDocument()
  })

  it('asks before marking a delivery as delivered', async () => {
    const user = userEvent.setup()
    api.completeDelivery.mockResolvedValue({ order_id: 'order_1', fleetbase_status: 'completed', outcome: 'delivered' })
    render(<DeliveriesPage />)
    await user.click(await screen.findByText('PO-000001'))

    await user.click(screen.getByRole('button', { name: 'Mark delivered' }))
    expect(api.completeDelivery).not.toHaveBeenCalled()
    await user.click(screen.getByRole('button', { name: 'Confirm delivered' }))
    await waitFor(() => expect(api.completeDelivery).toHaveBeenCalledWith(1))
  })

  it('needs a driver before dispatching', async () => {
    const user = userEvent.setup()
    api.getDeliveries.mockResolvedValue({
      deliveries: [delivery({ fleetbase_status: 'created', driver: null,
        tracking: { ...delivery().tracking, status: 'PENDING', current_position: null } })],
      ready_to_ship: [],
    })
    api.getDrivers.mockResolvedValue([{ id: 'driver_9', name: 'Asha', phone: null, online: true, status: null,
      vehicle_name: null, current_order: null, location: null, updated_at: null }])
    api.dispatchDelivery.mockResolvedValue({ order_id: 'order_1', fleetbase_status: 'dispatched', outcome: 'in_transit' })
    render(<DeliveriesPage />)
    await user.click(await screen.findByText('PO-000001'))

    const dispatch = screen.getByRole('button', { name: 'Assign & dispatch' })
    expect(dispatch).toBeDisabled()
    await waitFor(() => expect(screen.getByRole('option', { name: 'Asha (online)' })).toBeInTheDocument())
    await user.selectOptions(screen.getByRole('combobox'), 'driver_9')
    await user.click(dispatch)
    await waitFor(() => expect(api.dispatchDelivery).toHaveBeenCalledWith(1, 'driver_9'))
  })

  it('explains how to connect when Fleetbase is not configured', async () => {
    api.getFleetbaseStatus.mockResolvedValue({ ...status, configured: false })
    render(<DeliveriesPage />)
    expect(await screen.findByText(/Connect Fleetbase to dispatch drivers/)).toBeInTheDocument()
    expect(api.getDrivers).not.toHaveBeenCalled()
  })

  it('shows a viewer deliveries without any action they cannot take', async () => {
    permissions = new Set(['data.view'])
    const user = userEvent.setup()
    render(<DeliveriesPage />)
    await user.click(await screen.findByText('PO-000001'))
    expect(screen.getByText(/Fleetbase status/)).toBeInTheDocument()     // read-only detail stays
    expect(screen.queryByRole('button', { name: 'Mark delivered' })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Sync now' })).not.toBeInTheDocument()

    await user.click(screen.getByRole('tab', { name: 'Ready to ship (1)' }))
    expect(screen.getByText('PO-000002')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /PO-000002/ })).not.toBeInTheDocument()
    expect(screen.getByText(/logistics managers set up deliveries/)).toBeInTheDocument()

    await user.click(screen.getByRole('tab', { name: /Drivers/ }))
    expect(screen.queryByRole('button', { name: 'Add driver' })).not.toBeInTheDocument()
  })
})
