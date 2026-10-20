// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import { CompareFlow } from '../src/analysis/compare/CompareFlow'
import { tr } from '../src/i18n/i18n'
import type { Plan, Scenario } from '../src/types'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

const scenario = { engineers: ['E1', 'E2', 'E3'].map((id) => ({ id, name: `Инженер ${id}` })), orders: [] } as unknown as Scenario
const route = (engineer_id: string, ids: string[]) => ({ engineer_id, stops: ids.map((order_id, index) => ({ order_id, seq: index + 1, start: '10:00', finish: '10:30' })), distance_km: 1, end_time: '10:30', travel_min: 10 })
const plan = (id: string, routes: ReturnType<typeof route>[]) => ({ id, routes, unassigned: [], metrics: { urgent_assigned: 0, assigned: 3, orders_total: 3, engineers_used: routes.length, engineers_total: 3, distance_total_km: routes.length, distance_by_engineer: {} } }) as unknown as Plan
const before = plan('before', [route('E1', ['O1', 'O2']), route('E3', ['O3'])])
const after = plan('after', [route('E1', ['O1']), route('E2', ['O2']), route('E3', ['O3'])])
let root: Root
let host: HTMLDivElement

afterEach(() => {
  act(() => root.unmount())
  host.remove()
})

it.each(['source', 'target'])('requests the second selection after choosing only the %s engineer', (side) => {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  const onSelectEngineers = vi.fn()
  act(() => root.render(<CompareFlow before={before} after={after} scenario={scenario} beforeLabel="План А" afterLabel="План Б" selectedOrder={null} onSelectOrder={() => undefined} onSelectEngineers={onSelectEngineers} />))
  expect(host.querySelector('.cf-pair-head')?.textContent).toContain('Инженер E1 → Инженер E2')

  act(() => host.querySelector<HTMLButtonElement>(`[data-side="${side}"][data-engineer="E3"]`)!.click())

  expect(onSelectEngineers).toHaveBeenLastCalledWith(['E3'])
  expect(host.querySelectorAll('.cf-ribbon')).toHaveLength(1)
  expect(host.querySelector('.cf-pair-scroll')?.textContent).toBe(tr('ui.compare.pair.pick'))
  expect(host.querySelector('.cf-pair-head')).toBeNull()

  const otherSide = side === 'source' ? 'target' : 'source'
  act(() => host.querySelector<HTMLButtonElement>(`[data-side="${otherSide}"][data-engineer="E3"]`)!.click())
  expect(host.querySelector('.cf-pair-head')?.textContent).toContain('Инженер E3')

  act(() => host.querySelector<HTMLButtonElement>('.cf-flow-reset')!.click())
  expect(host.querySelector('.cf-pair-head')?.textContent).toContain('Инженер E1 → Инженер E2')
})
