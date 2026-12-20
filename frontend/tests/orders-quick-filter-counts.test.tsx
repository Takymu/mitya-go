// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'

import { OrderQuickFilters } from '../src/lists/OrdersTable'
import type { Order, Plan, Scenario } from '../src/types'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

it('counts each quick filter after search and tag filters, independent of the selected quick filter', () => {
  const base = {
    external_id: '',
    address: 'Москва, улица 1',
    district: 'Центр',
    skill: 'local',
    work_type: 'Подключение',
    window_start: '10:00',
    window_end: '12:00',
    priority: 'normal',
    priority_tier: 2,
    attributes: {},
  } as Order
  const scenario = {
    orders: [
      { ...base, id: '307811517', priority: 'urgent', priority_tier: 1 },
      { ...base, id: '307815558' },
      { ...base, id: 'other', priority: 'urgent', priority_tier: 1 },
    ],
    engineers: [],
  } as Scenario
  const plan = { routes: [{ engineer_id: 'E1', stops: [{ order_id: '307811517', start: '10:00' }] }] } as Plan
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  const props = {
    scenario,
    plan,
    required: new Set(['307815558']),
    query: '3078',
    selectedTags: ['district:центр'],
    tagIndex: { order: {}, engineer: {} },
    onFilter: vi.fn(),
  }
  const counts = () => [...host.querySelectorAll('.ls-filter .n')].map((count) => count.textContent)

  try {
    act(() => root.render(<OrderQuickFilters {...props} filter="unplaced" />))
    expect(counts()).toEqual(['2', '1', '1', '1'])
    act(() => root.render(<OrderQuickFilters {...props} filter="urgent" />))
    expect(counts()).toEqual(['2', '1', '1', '1'])
    act(() => root.render(<OrderQuickFilters {...props} filter="urgent" selectedTags={['district:юг']} />))
    expect(counts()).toEqual(['0', '0', '0'])
  } finally {
    act(() => root.unmount())
    host.remove()
  }
})
