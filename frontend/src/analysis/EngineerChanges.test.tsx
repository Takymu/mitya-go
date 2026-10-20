// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, test } from 'vitest'

import type { Plan, Route, Scenario, Stop } from '../types'
import { EngineerChanges } from './EngineerChanges'

const host = document.createElement('div')
document.body.append(host)
Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
const root = createRoot(host)

afterEach(() => {
  act(() => root.render(<></>))
})

function stop(order_id: string, start: string, seq: number): Stop {
  return { order_id, start, seq } as Stop
}

function route(engineer_id: string, stops: Stop[], travel_min: number, work_min: number, distance_km: number): Route {
  return { engineer_id, stops, travel_min, work_min, distance_km } as Route
}

test('engineer changes show transfers and shifts, then include unchanged engineers on request', () => {
  const scenario = {
    engineers: [
      { id: 'e1', name: 'Инженер 01' },
      { id: 'e2', name: 'Инженер 02' },
      { id: 'e3', name: 'Инженер 03' },
    ],
    orders: [
      { id: 'V-001', external_id: '69967' },
      { id: 'V-002', external_id: '69968' },
      { id: 'V-003', external_id: '69969' },
    ],
  } as Scenario
  const before = {
    routes: [route('e1', [stop('V-001', '10:00', 1), stop('V-002', '14:00', 2)], 40, 100, 12), route('e2', [], 0, 0, 0)],
    unassigned: [{ order_id: 'V-003' }],
    metrics: { distance_by_engineer: { e1: 12, e2: 0 } },
  } as unknown as Plan
  const after = {
    routes: [route('e1', [stop('V-002', '14:30', 1)], 30, 110, 8), route('e2', [stop('V-001', '10:15', 1), stop('V-003', '16:00', 2)], 25, 80, 9)],
    unassigned: [],
    metrics: { distance_by_engineer: { e1: 8, e2: 9 } },
  } as unknown as Plan

  act(() => root.render(<EngineerChanges before={before} after={after} scenario={scenario} onClose={() => {}} />))
  expect(host.querySelectorAll('.ec-row')).toHaveLength(2)
  expect(host.querySelector('.ec-row')?.textContent).toContain('Инженер 02')
  expect(host.textContent).toContain('передал 1: Инженер 02')
  expect(host.textContent).toContain('получил 1 от: Инженер 01')
  expect(host.textContent).toContain('−4,0 км')

  const engineerOne = [...host.querySelectorAll('.ec-row')].find((row) => row.querySelector('.ec-name')?.textContent === 'Инженер 01') as HTMLElement
  expect(engineerOne.querySelector('summary .ec-chevron')).not.toBeNull()
  act(() => (engineerOne.querySelector('summary') as HTMLElement).click())
  expect((engineerOne as HTMLDetailsElement).open).toBe(true)
  expect(host.textContent).toContain('V-001 10:00 · передана: Инженер 02')
  expect(host.textContent).toContain('V-002 · сдвинута 14:00 → 14:30')
  expect(host.textContent).toContain('V-003 16:00 · была без исполнителя')
  expect(host.textContent).not.toContain('69967')

  const filter = host.querySelector('.ec-filter input') as HTMLInputElement
  act(() => filter.click())
  expect(host.querySelectorAll('.ec-row')).toHaveLength(3)
  expect(host.textContent).toContain('Инженер 03')
})
