// @vitest-environment jsdom
import { act, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'

import type { Candidate, Engineer, Plan, Scenario } from '../src/types'

const deferred = vi.hoisted(() => ({ resolvers: [] as Array<(value: { state: 'ready'; rows: Candidate[] }) => void> }))

vi.mock('../src/components/useJobCandidates', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/components/useJobCandidates')>()
  return {
    ...actual,
    fetchCandidates: vi.fn(
      () =>
        new Promise((resolve) => {
          deferred.resolvers.push(resolve as (value: { state: 'ready'; rows: Candidate[] }) => void)
        }),
    ),
  }
})

import { Schedule } from '../src/components/Schedule'

const engineer = (id: string, name: string): Engineer => ({
  id,
  name,
  skills: ['local'],
  transport: 'car',
  shift_start: '09:00',
  shift_end: '18:00',
  start: { address: 'Офис', lat: 55.7, lon: 37.6 },
})

const scenario: Scenario = {
  region: 'test',
  office: { address: 'Офис', lat: 55.7, lon: 37.6 },
  engineers: [engineer('E1', 'Инженер 1'), engineer('E2', 'Инженер 2')],
  orders: [order('V-001'), order('V-002')],
} as unknown as Scenario

function order(id: string) {
  return {
    id,
    external_id: '',
    address: `Улица ${id}`,
    address_normalized: `Улица ${id}`,
    district: 'Центр',
    lat: 55.71,
    lon: 37.61,
    geocode_quality: 'exact',
    skill: 'local',
    work_type: 'Подключение',
    description: '',
    duration_min: 60,
    window_start: '10:00',
    window_end: '12:00',
    priority: 'normal',
    priority_tier: 2,
    required_transport: null,
    attributes: {},
  }
}

function stop(orderId: string) {
  return {
    order_id: orderId,
    seq: 1,
    travel_km: 2,
    travel_min: 10,
    arrival: '10:00',
    wait_min: 0,
    start: '10:00',
    finish: '10:30',
    locked: false,
    late_min: 0,
    departure: '10:30',
  }
}

const plan: Plan = {
  id: 'p1',
  region: 'test',
  created_at: '2026-09-29T10:00:00Z',
  routes: [
    { engineer_id: 'E1', distance_km: 10, duration_min: 180, stops: [stop('V-002')], break: null },
    { engineer_id: 'E2', distance_km: 8, duration_min: 160, stops: [stop('V-002')], break: null },
  ],
  metrics: { assigned: 2, unassigned: 0, distance_total_km: 18, engineers_used: 2 },
} as unknown as Plan

const rows: Candidate[] = [
  {
    engineer_id: 'E1',
    feasible: true,
    reason_code: null,
    reason: null,
    position: 1,
    arrival: '10:30',
    start: '10:30',
    added_km: 1.2,
    donor_removed_km: 0,
    total_delta_km: 1.2,
    shifted: [],
    preview_routes: { E1: ['V-002', 'V-001'] },
  },
  {
    engineer_id: 'E2',
    feasible: false,
    reason_code: 'CAPACITY',
    reason: 'Заявка не помещается в маршрут',
    position: null,
    arrival: null,
    start: null,
    added_km: null,
    donor_removed_km: 0,
    total_delta_km: null,
    shifted: [],
    preview_routes: {},
  },
]

const noop = () => undefined

let root: Root | null = null
let host: HTMLElement | null = null

function mount(element: ReactNode): HTMLElement {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  act(() => root!.render(element))
  return host
}

function rerender(element: ReactNode) {
  act(() => root!.render(element))
}

async function flush() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0))
  })
}

async function settle() {
  await act(async () => {
    for (const resolve of deferred.resolvers.splice(0)) {
      resolve({ state: 'ready', rows })
    }
    await new Promise((resolve) => setTimeout(resolve, 0))
  })
}

function schedule(draggingOrder: string | null, busy = false, onAssign = vi.fn(async () => ({ ok: true, text: 'Заявка отдана' }))) {
  return (
    <Schedule
      scenario={scenario}
      plan={plan}
      now={null}
      nowLabel=""
      selectedOrder={null}
      selectedEngineer={null}
      changed={new Set()}
      unavailable={new Set()}
      busy={busy}
      previewing={false}
      onSelectOrder={noop}
      onGoToOrder={noop}
      onSelectEngineer={noop}
      onAssign={onAssign}
      draggingOrder={draggingOrder}
    />
  )
}

function names(box: HTMLElement): string[] {
  return [...box.querySelectorAll('.g-row')].map((row) => row.querySelector('.g-name-text')?.textContent ?? '')
}

function drop(target: Element) {
  const event = new Event('drop', { bubbles: true, cancelable: true })
  Object.defineProperty(event, 'dataTransfer', { value: { getData: () => 'V-001' } })
  act(() => {
    target.dispatchEvent(event)
  })
}

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
  deferred.resolvers = []
  vi.clearAllMocks()
})

describe('cancelled drag', () => {
  it('ignores the candidate response that returns after the drag is cancelled', async () => {
    const box = mount(schedule('V-001'))
    await flush()
    expect(deferred.resolvers).toHaveLength(1)

    rerender(schedule(null))
    await settle()

    expect(names(box)).toEqual(['Инженер 1', 'Инженер 2'])
    expect(box.querySelector('.g-row.can, .g-row.cannot')).toBeNull()
    expect(box.querySelector('.drag-preview')).toBeNull()
  })

  it('does not assign when planning becomes busy while the candidates load', async () => {
    const assign = vi.fn(async () => ({ ok: true, text: 'Заявка отдана' }))
    const box = mount(schedule('V-001', false, assign))
    await flush()
    const target = box.querySelector('.g-row')!

    drop(target)
    rerender(schedule('V-001', true, assign))
    await settle()

    expect(assign).not.toHaveBeenCalled()
  })
})
