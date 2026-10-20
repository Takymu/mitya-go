// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import type { Engineer, Plan, Scenario } from '../../types'
import { EngineerPair } from './EngineerPair'
import { OrderTrace } from './OrderTrace'
import { buildFlowModel } from './flow'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

const engineers = ['E1', 'E2', 'E3'].map((id) => ({ id, name: 'Иван Иванов' })) as Engineer[]
const scenario = { engineers, orders: [] } as unknown as Scenario
const route = (engineer_id: string, ids: string[]) => ({
  engineer_id,
  stops: ids.map((order_id, index) => ({ order_id, seq: index + 1, start: '10:00', finish: '10:30' })),
  distance_km: 1,
  end_time: '10:30',
  travel_min: 10,
})
const plan = (id: string, routes: ReturnType<typeof route>[]) => ({
  id, routes, unassigned: [],
  metrics: { urgent_assigned: 0, assigned: 3, engineers_used: routes.length, distance_total_km: routes.length, distance_by_engineer: {} },
}) as unknown as Plan
const before = plan('before', [route('E1', ['received']), route('E2', ['kept', 'lost'])])
const after = plan('after', [route('E2', ['kept', 'received']), route('E3', ['lost'])])
const model = buildFlowModel(before, after, scenario)
let root: Root | null = null
let host: HTMLDivElement | null = null

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
})

it('counts each received and lost order once when an engineer is compared with themselves', () => {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  act(() => root!.render(<EngineerPair model={model} engineers={engineers} from="E2" to="E2" focusOrder={null} beforeLabel="А" afterLabel="Б" onPickOrder={vi.fn()} />))
  expect(host.querySelector('.cf-pair-stat[data-kind="kept"] dd')?.textContent).toBe('1')
  expect(host.querySelector('.cf-pair-stat[data-kind="gained"] dd')?.textContent).toBe('1')
  expect(host.querySelector('.cf-pair-stat[data-kind="lost"] dd')?.textContent).toBe('1')
  expect(host.querySelectorAll('.cf-pair-list[data-kind="gained"] .cf-order')).toHaveLength(1)
  expect(host.querySelectorAll('.cf-pair-list[data-kind="lost"] .cf-order')).toHaveLength(1)
})

it('describes a transfer between distinct engineer IDs even when their names match', () => {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  act(() => root!.render(<OrderTrace orders={model.orders} engineers={engineers} focusOrder={null} onPick={vi.fn()} />))
  const routes = [...host.querySelectorAll('.cf-order')].map((order) => [order.querySelector('.cf-order-id')?.textContent, order.querySelector('.cf-order-route')?.textContent])
  expect(routes).toContainEqual(['received', 'Иван Иванов → Иван Иванов'])
  expect(routes).toContainEqual(['lost', 'Иван Иванов → Иван Иванов'])
  expect(routes).toContainEqual(['kept', 'Иван Иванов, без изменений'])
})
