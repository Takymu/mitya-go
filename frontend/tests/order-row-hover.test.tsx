// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'

import { OrdersTable } from '../src/lists/OrdersTable'
import type { Order, Plan, Scenario } from '../src/types'

vi.mock('../src/shell/useObjectContextMenu', () => ({ useObjectContextMenu: () => ({ handlers: {}, menu: null }) }))
Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

function order(id: string): Order {
  return {
    id, external_id: '', address: 'Улица 1, дом 2', address_normalized: 'Улица 1, дом 2', district: 'Центр',
    lat: 55.71, lon: 37.61, geocode_quality: 'exact', skill: 'local', work_type: 'Подключение',
    description: '', duration_min: 60, window_start: '10:00', window_end: '12:00', priority: 'normal',
    priority_tier: 2, required_transport: null, attributes: {},
  } as unknown as Order
}

it('previews the row engineer on hover and keyboard focus', async () => {
  const scenario = {
    region: 'test', office: { address: 'Офис', lat: 55.7, lon: 37.6 },
    engineers: [{ id: 'E-01', name: 'Инженер 01', transport: 'car' }],
    orders: [order('V-001'), order('V-002')],
  } as unknown as Scenario
  const plan = {
    id: 'p1', region: 'test', routes: [{
      engineer_id: 'E-01', distance_km: 1, duration_min: 60,
      stops: [{ order_id: 'V-001', seq: 1, travel_km: 1, travel_min: 10, arrival: '10:00', wait_min: 0, start: '10:00', finish: '11:00', locked: false, late_min: 0, departure: '11:00' }],
    }], unassigned: [], metrics: { assigned: 1, unassigned: 1, distance_total_km: 1, engineers_used: 1 },
  } as unknown as Plan
  const onHoverEngineer = vi.fn()
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  await act(async () => root.render(<OrdersTable
    scenario={scenario} plan={plan} filter="all" query="" selectedOrder={null}
    onSelectOrder={vi.fn()} onGoToOrder={vi.fn()} changed={new Set()} required={new Set()}
    onToggleRequired={vi.fn()} onHoverEngineer={onHoverEngineer}
  />))
  const rows = host.querySelectorAll('tr.ls-row')
  expect(rows).toHaveLength(2)
  const assigned = [...rows].find((row) => row.getAttribute('data-context-id') === 'V-001')!
  const unplaced = [...rows].find((row) => row.getAttribute('data-context-id') === 'V-002')!
  await act(async () => assigned.dispatchEvent(new MouseEvent('mouseover', { bubbles: true })))
  expect(onHoverEngineer).toHaveBeenLastCalledWith('E-01')
  await act(async () => unplaced.dispatchEvent(new MouseEvent('mouseover', { bubbles: true })))
  expect(onHoverEngineer).toHaveBeenLastCalledWith(null)
  await act(async () => (assigned as HTMLElement).focus())
  expect(onHoverEngineer).toHaveBeenLastCalledWith('E-01')
  await act(async () => (document.activeElement as HTMLElement).blur())
  expect(onHoverEngineer).toHaveBeenLastCalledWith(null)
  act(() => root.unmount())
  host.remove()
})
