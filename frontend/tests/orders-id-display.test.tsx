// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'

import { OrdersTable } from '../src/lists/OrdersTable'
import type { Order, Scenario } from '../src/types'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

it('shows the external suffix of a day-prefixed ID and keeps the complete ID available', () => {
  const longId = 'vostok-20260928-307815558'
  const order = {
    id: longId,
    external_id: '307815558',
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
  const scenario = { orders: [order, { ...order, id: 'V-001', external_id: '74198' }], engineers: [] } as Scenario
  const host = document.createElement('div')
  const style = document.createElement('style')
  style.textContent = readFileSync('src/lists/OrdersTable.css', 'utf8')
  document.head.append(style)
  document.body.append(host)
  const root = createRoot(host)

  try {
    act(() => root.render(
      <OrdersTable scenario={scenario} plan={null} filter="all" query="" selectedOrder={null} onSelectOrder={vi.fn()} onGoToOrder={vi.fn()} changed={new Set()} required={new Set()} onToggleRequired={vi.fn()} />,
    ))

    const long = host.querySelector<HTMLElement>(`.ls-row[data-context-id="${longId}"] .ls-id b`)!
    const short = host.querySelector<HTMLElement>('.ls-row[data-context-id="V-001"] .ls-id b')!
    expect(long.textContent).toBe('…307815558')
    expect(long.title).toBe(longId)
    expect(getComputedStyle(long).textOverflow).toBe('ellipsis')
    expect(short.textContent).toBe('V-001')
    expect(short.title).toBe('V-001')
  } finally {
    act(() => root.unmount())
    host.remove()
    style.remove()
  }
})
