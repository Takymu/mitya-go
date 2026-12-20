// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'

import { OrdersTable } from '../src/lists/OrdersTable'
import type { Order, Plan, Scenario } from '../src/types'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

const order = {
  id: 'V-001',
  external_id: '',
  address: 'г. Москва, улица 1, дом 2',
  district: 'Центр',
  skill: 'emergency',
  work_type: 'Глобальная проблема',
  window_start: '10:00',
  window_end: '12:00',
  priority: 'urgent',
  priority_tier: 1,
  attributes: {},
} as Order

const engineer = { id: 'E1', name: 'Александров Александр Александрович' }
const scenario = {
  orders: [order, { ...order, id: 'V-002' }, { ...order, id: 'V-003', attributes: { cancelled_at: '09:00' } }],
  engineers: [engineer],
} as Scenario
const plan = {
  routes: [{ engineer_id: engineer.id, stops: [{ order_id: order.id, start: '10:00', locked: true }] }],
  unassigned: [{ order_id: 'V-002', detail: 'Не размещена в этом расчёте' }],
} as Plan

it('keeps assigned, unplaced and cancelled orders in aligned native table cells', () => {
  const host = document.createElement('div')
  const style = document.createElement('style')
  style.textContent = readFileSync('src/lists/OrdersTable.css', 'utf8')
  document.head.append(style)
  document.body.append(host)
  const root = createRoot(host)
  const select = vi.fn()

  try {
    act(() => root.render(
      <OrdersTable
        scenario={scenario}
        plan={plan}
        filter="all"
        query=""
        selectedOrder={null}
        onSelectOrder={select}
        onGoToOrder={vi.fn()}
        changed={new Set()}
        required={new Set()}
        onToggleRequired={vi.fn()}
      />,
    ))

    const table = host.querySelector('table')!
    const headers = [...table.querySelectorAll('th')]
    expect(headers).toHaveLength(9)
    expect(headers.every((header) => header.scope === 'col')).toBe(true)
    expect(headers.slice(5).map((header) => header.textContent)).toEqual(['Метка', 'Статус', 'Инженер', 'Старт'])

    const rows = [...table.tBodies[0].rows]
    expect(rows).toHaveLength(3)
    for (const row of rows) {
      expect(row.cells).toHaveLength(headers.length)
      expect([...row.cells].map((cell) => getComputedStyle(cell).display)).toEqual(Array(9).fill('table-cell'))
      expect(row.cells[5].querySelector('.ls-priority')).not.toBeNull()
      expect(row.cells[6].querySelector('.ls-status')).not.toBeNull()
      expect(row.cells[7].classList.contains('ls-engineer')).toBe(true)
      expect(row.cells[8].classList.contains('ls-start')).toBe(true)
    }

    const assigned = rows.find((row) => row.querySelector('.ls-id b')?.textContent === order.id)!
    const engineerCell = assigned.cells[7]
    expect(engineerCell.querySelectorAll('.dot')).toHaveLength(1)
    expect(engineerCell.querySelector('.dot')?.getAttribute('aria-hidden')).toBe('true')
    expect(engineerCell.querySelector('.ls-engineer-name')?.textContent).toBe(engineer.name)
    expect(engineerCell.querySelector('.ls-engineer-name')?.getAttribute('title')).toBe(engineer.name)
    expect(getComputedStyle(engineerCell.firstElementChild!).display).toBe('flex')
    expect(engineerCell.querySelector('svg')).not.toBeNull()
    expect(engineerCell.querySelector('.tag, .tag-chip, button')).toBeNull()
    expect(assigned.cells[8].textContent).toBe('10:00')

    for (const row of rows.filter((candidate) => candidate !== assigned)) {
      expect(row.cells[7].textContent).toBe('не назначен')
      expect(row.cells[7].querySelector('.dot')).toBeNull()
      expect(row.cells[8].textContent).toBe('')
    }

    act(() => engineerCell.dispatchEvent(new MouseEvent('click', { bubbles: true })))
    act(() => assigned.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })))
    expect(select.mock.calls).toEqual([[order.id], [order.id]])
  } finally {
    act(() => root.unmount())
    host.remove()
    style.remove()
  }
})
