// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import type { Plan, Scenario } from '../../types'
import { CompareFlow } from './CompareFlow'
import { layoutFlow, ROW_GAP, ROW_MIN, visibleFlow, type FlowModel } from './flow'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const engineers = ['E1', 'E2', 'E3'].map((id) => ({ id, name: `Инженер ${id}` }))
const scenario = { engineers, orders: [] } as unknown as Scenario
const route = (engineer_id: string, ids: string[]) => ({
  engineer_id,
  stops: ids.map((order_id, index) => ({ order_id, seq: index + 1, start: '10:00', finish: '10:30' })),
  distance_km: 1,
  end_time: '10:30',
  travel_min: 10,
})
const makePlan = (id: string, routes: ReturnType<typeof route>[]) => ({
  id,
  routes,
  unassigned: [],
  metrics: {
    urgent_assigned: 0, assigned: 3, orders_total: 3, engineers_used: routes.length,
    engineers_total: 3, distance_total_km: routes.length, distance_by_engineer: {},
  },
}) as unknown as Plan
const before = makePlan('before', [route('E1', ['O1', 'O2']), route('E3', ['O3'])])
const after = makePlan('after', [route('E1', ['O1']), route('E2', ['O2']), route('E3', ['O3'])])
let root: Root | null = null
let host: HTMLDivElement | null = null

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
})

it('shows the full overview, then only engineers linked to the selected engineer and restores all', () => {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  const onSelectEngineers = vi.fn()
  act(() => root!.render(<CompareFlow before={before} after={after} scenario={scenario} beforeLabel="План A" afterLabel="План B" selectedOrder={null} onSelectOrder={() => undefined} onSelectEngineers={onSelectEngineers} />))

  expect(host.querySelectorAll('.cf-summary-row')).toHaveLength(4)
  expect(host.querySelector('.cf-flow-col')).not.toBeNull()
  expect(host.querySelector('.cf-pair-col')?.textContent).toContain('Между инженерами')
  expect(host.querySelector('.cf-orders-col')).toBeNull()
  expect(host.querySelector('input[type="search"]')).toBeNull()
  expect(host.querySelectorAll('.cf-ribbon')).toHaveLength(3)
  expect(host.querySelector('.cf-pair-head h3')?.textContent).toContain('Инженер E1 → Инженер E2')
  expect(host.querySelector('.cf-flow-reset')).toBeNull()
  expect(host.querySelector('.cf-col-sub')?.textContent).toBe('Из А в Б')

  act(() => host!.querySelector<HTMLButtonElement>('[data-side="source"][data-engineer="E1"]')!.click())
  expect(host.querySelectorAll('.cf-ribbon')).toHaveLength(2)
  expect(host.querySelector('[data-side="target"][data-engineer="E2"]')).not.toBeNull()
  expect(host.querySelector('[data-side="target"][data-engineer="E3"]')).toBeNull()
  expect(onSelectEngineers).toHaveBeenLastCalledWith(['E1'])

  act(() => host!.querySelector<HTMLButtonElement>('[data-side="target"][data-engineer="E2"]')!.click())
  expect(host.querySelectorAll('.cf-ribbon')).toHaveLength(1)
  expect(onSelectEngineers).toHaveBeenLastCalledWith(['E1', 'E2'])
  expect(host.querySelector('.cf-pair-head h3')?.textContent).toContain('Инженер E1 → Инженер E2')

  act(() => host!.querySelector<HTMLButtonElement>('.cf-flow-reset')!.click())
  expect(host.querySelectorAll('.cf-ribbon')).toHaveLength(3)
  expect(host.querySelector('[data-side="target"][data-engineer="E3"]')).not.toBeNull()
})

it('lays out 500 engineers in a scrollable height and filters a source in one pass', () => {
  const rows = Array.from({ length: 500 }, (_, index) => `E${index}`)
  const bands = rows.map((id) => ({ from: id, to: id, orders: [id] }))
  const counts = Object.fromEntries(rows.map((id) => [id, 1]))
  const model = { rows, bands, sourceCount: counts, targetCount: counts, nodes: rows.map((id) => ({ id })) } as FlowModel
  const layout = layoutFlow(model, 1, ROW_MIN, ROW_GAP)
  expect(layout.nodes).toHaveLength(500)
  expect(layout.ribbons).toHaveLength(500)
  expect(layout.height).toBeGreaterThan(500 * ROW_MIN)
  expect(visibleFlow(model, { from: 'E42', to: null }).bands).toHaveLength(1)
})

it('describes each metric improvement and regression from A to B when coverage differs', () => {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  const improved = { ...after, metrics: { ...after.metrics, assigned: 4, engineers_used: 1, distance_total_km: 1 } }
  act(() => root!.render(<CompareFlow before={before} after={improved} scenario={scenario} beforeLabel="План А" afterLabel="План Б" selectedOrder={null} onSelectOrder={() => undefined} onSelectEngineers={() => undefined} />))
  const rows = [...host.querySelectorAll('.cf-summary-row')]
  expect(rows[1].classList.contains('better')).toBe(true)
  expect(rows[1].querySelector('.cf-summary-delta')?.textContent).toBe('Лучше +1')
  expect(rows[2].querySelector('.cf-summary-delta')?.textContent).toBe('Лучше −1')
  expect(rows[3].classList.contains('better')).toBe(true)
  expect(rows[3].querySelector('.cf-summary-direction')?.textContent).toBe('Лучше ')
  act(() => root!.render(<CompareFlow before={improved} after={before} scenario={scenario} beforeLabel="План А" afterLabel="План Б" selectedOrder={null} onSelectOrder={() => undefined} onSelectEngineers={() => undefined} />))
  expect(host.querySelectorAll('.cf-summary-row')[1].querySelector('.cf-summary-delta')?.textContent).toBe('Хуже −1')
})
