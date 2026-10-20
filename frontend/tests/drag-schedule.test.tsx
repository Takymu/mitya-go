// @vitest-environment jsdom
import { act, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { Gantt } from '../src/components/Gantt'
import { Schedule } from '../src/components/Schedule'
import * as candidates from '../src/components/useJobCandidates'
import type { Candidate, Engineer, Plan, Scenario } from '../src/types'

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
  engineers: [engineer('E1', 'Инженер 1'), engineer('E2', 'Инженер 2'), engineer('E3', 'Инженер 3')],
  orders: [
    order('V-001', 55.71, 37.61),
    order('V-002', 55.72, 37.62),
    order('V-003', 55.73, 37.63),
  ],
} as unknown as Scenario

function order(id: string, lat: number, lon: number) {
  return {
    id,
    external_id: '',
    address: `Улица ${id}`,
    address_normalized: `Улица ${id}`,
    district: 'Центр',
    lat,
    lon,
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

const plan: Plan = {
  id: 'p1',
  region: 'test',
  created_at: '2026-09-29T10:00:00Z',
  routes: [
    {
      engineer_id: 'E1',
      distance_km: 10,
      duration_min: 180,
      stops: [stop('V-002', '10:00')],
      break: null,
    },
    {
      engineer_id: 'E2',
      distance_km: 8,
      duration_min: 160,
      stops: [stop('V-003', '10:00')],
      break: null,
    },
  ],
  metrics: { assigned: 2, unassigned: 1, distance_total_km: 18, engineers_used: 2 },
} as unknown as Plan

function stop(orderId: string, start: string) {
  return {
    order_id: orderId,
    seq: 1,
    travel_km: 2,
    travel_min: 10,
    arrival: start,
    wait_min: 0,
    start,
    finish: start,
    locked: false,
    late_min: 0,
    departure: start,
  }
}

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
    feasible: true,
    reason_code: null,
    reason: null,
    position: 0,
    arrival: '09:50',
    start: '09:50',
    added_km: 0.4,
    donor_removed_km: 0,
    total_delta_km: 0.4,
    shifted: [],
    preview_routes: { E2: ['V-001', 'V-003'] },
  },
  {
    engineer_id: 'E3',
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

const carried = { orderId: 'V-001', rows }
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

async function flush() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0))
  })
}

function names(box: HTMLElement): string[] {
  return [...box.querySelectorAll('.g-row')].map((row) => row.querySelector('.g-name-text')?.textContent ?? '')
}

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
  vi.restoreAllMocks()
})

describe('drag an order to the schedule', () => {
  const schedule = (current: Plan, assign = vi.fn(async () => ({ ok: true, text: 'Готово' })), draggingOrder: string | null = null, onRefusal?: (text: string) => void) => (
    <Schedule scenario={scenario} plan={current} now={null} nowLabel="" selectedOrder={null} selectedEngineer={null} changed={new Set()} unavailable={new Set()} busy={false} previewing={false} onSelectOrder={noop} onGoToOrder={noop} onSelectEngineer={noop} onAssign={assign} draggingOrder={draggingOrder} onRefusal={onRefusal} />
  )

  it.each(['plan', 'version', 'unmount'])('discards a delayed drop after a source %s change', async (change) => {
    let resolve!: (value: Awaited<ReturnType<typeof candidates.fetchCandidates>>) => void
    vi.spyOn(candidates, 'fetchCandidates').mockImplementation(() => new Promise((done) => { resolve = done }))
    const assign = vi.fn(async () => ({ ok: true, text: 'Готово' }))
    mount(schedule({ ...plan, version: 1 }, assign))
    const target = host!.querySelector('.g-row')!
    const drop = new Event('drop', { bubbles: true, cancelable: true })
    Object.defineProperty(drop, 'dataTransfer', { value: { getData: () => 'V-001' } })
    act(() => target.dispatchEvent(drop))
    act(() => root!.render(change === 'unmount' ? null : schedule({ ...plan, id: change === 'plan' ? 'p2' : plan.id, version: 2 }, assign)))

    await act(async () => resolve({ state: 'ready', rows }))

    expect(assign).not.toHaveBeenCalled()
    expect(host!.querySelector('.drop-card')).toBeNull()
  })

  it.each(['mounted', 'plan', 'version', 'unmount'])('handles an already started assignment refusal after %s', async (change) => {
    const fetch = vi.spyOn(candidates, 'fetchCandidates').mockResolvedValue({ state: 'ready', rows })
    let finish!: (value: { ok: boolean; text: string }) => void
    const assign = vi.fn(() => new Promise<{ ok: boolean; text: string }>((resolve) => { finish = resolve }))
    const refusal = vi.fn()
    const current = { ...plan, version: 1 }
    mount(schedule(current, assign, 'V-001', refusal))
    await flush()
    const target = host!.querySelector('.g-row')!
    const drop = new Event('drop', { bubbles: true, cancelable: true })
    Object.defineProperty(drop, 'dataTransfer', { value: { getData: () => 'V-001' } })
    act(() => target.dispatchEvent(drop))
    expect(assign).toHaveBeenCalledTimes(1)
    expect(fetch).toHaveBeenCalledTimes(1)
    if (change !== 'mounted') {
      act(() => root!.render(change === 'unmount' ? null : schedule({ ...current, id: change === 'plan' ? 'p2' : current.id, version: 2 }, assign, null, refusal)))
    }
    await act(async () => finish({ ok: false, text: 'Назначение отклонено' }))

    if (change === 'mounted' || change === 'unmount') {
      expect(refusal).toHaveBeenCalledWith('Назначение отклонено')
    } else {
      expect(refusal).not.toHaveBeenCalled()
    }
  })

  it('reloads cached previews after the version of the same plan changes', async () => {
    const fetch = vi.spyOn(candidates, 'fetchCandidates').mockResolvedValue({ state: 'ready', rows })
    mount(schedule({ ...plan, version: 1 }, undefined, 'V-001'))
    await flush()
    act(() => root!.render(schedule({ ...plan, version: 1 })))
    act(() => root!.render(schedule({ ...plan, version: 2 }, undefined, 'V-001')))
    await flush()

    expect(fetch).toHaveBeenCalledTimes(2)
  })

  it('discards a pending preview after the version of the same plan changes', async () => {
    let resolve!: (value: Awaited<ReturnType<typeof candidates.fetchCandidates>>) => void
    const fetch = vi.spyOn(candidates, 'fetchCandidates')
      .mockImplementationOnce(() => new Promise((done) => { resolve = done }))
      .mockResolvedValue({ state: 'ready', rows: rows.filter((row) => row.engineer_id !== 'E1') })
    mount(schedule({ ...plan, version: 1 }, undefined, 'V-001'))
    act(() => root!.render(schedule({ ...plan, version: 2 }, undefined, 'V-001')))
    await flush()
    await act(async () => resolve({ state: 'ready', rows }))

    expect(fetch).toHaveBeenCalledTimes(2)
    expect(host!.querySelectorAll('.g-row.cannot')).toHaveLength(2)
  })

  it('puts suitable engineers first by arrival and keeps the unsuitable below the divider', () => {
    const box = mount(
      <Gantt
        scenario={scenario}
        plan={plan}
        now={null}
        nowLabel=""
        selectedOrder={null}
        selectedEngineer={null}
        changed={new Set()}
        unavailable={new Set()}
        onSelectOrder={noop}
        onSelectEngineer={noop}
        onDropVisit={noop}
        onCarryVisit={noop}
        carried={carried}
        dropTarget={null}
      />,
    )

    expect(names(box)).toEqual(['Инженер 2', 'Инженер 1', 'Инженер 3'])
    expect(box.querySelectorAll('.g-row.cannot')).toHaveLength(1)
    expect(box.querySelector('.g-divider')?.textContent).toContain('Не могут взять: 1')
    expect(box.querySelector('.g-row.cannot .g-refusal')?.textContent).toBe('Заявка не помещается в маршрут')
  })

  it('shows the mini map and the arrival when an engineer row is under the pointer', async () => {
    mount(
      <Schedule
        scenario={scenario}
        plan={plan}
        now={null}
        nowLabel=""
        selectedOrder={null}
        selectedEngineer={null}
        changed={new Set()}
        unavailable={new Set()}
        busy={false}
        previewing={false}
        onSelectOrder={noop}
        onGoToOrder={noop}
        onSelectEngineer={noop}
        onAssign={async () => ({ ok: true, text: 'Готово' })}
        draggingOrder="V-001"
        dragRows={carried}
      />,
    )
    await flush()

    const target = [...host!.querySelectorAll('.g-row')].find((row) => row.textContent?.includes('Инженер 1'))!
    await act(async () => {
      target.dispatchEvent(new Event('dragover', { bubbles: true, cancelable: true }))
    })

    expect(host!.querySelector('.drag-preview')).not.toBeNull()
    expect(host!.querySelector('.drag-preview')?.textContent).toContain('прибудет 10:30')
    expect(host!.querySelector('.drag-preview')?.textContent).toContain('+1,2 км')
  })

  it('sends the assign command when the order is dropped on a suitable row', async () => {
    const assign = vi.fn(async () => ({ ok: true, text: 'Заявка отдана' }))
    mount(
      <Schedule
        scenario={scenario}
        plan={plan}
        now={null}
        nowLabel=""
        selectedOrder={null}
        selectedEngineer={null}
        changed={new Set()}
        unavailable={new Set()}
        busy={false}
        previewing={false}
        onSelectOrder={noop}
        onGoToOrder={noop}
        onSelectEngineer={noop}
        onAssign={assign}
        draggingOrder="V-001"
        dragRows={carried}
      />,
    )
    await flush()

    const target = [...host!.querySelectorAll('.g-row')].find((row) => row.textContent?.includes('Инженер 2'))!
    const drop = new Event('drop', { bubbles: true, cancelable: true })
    Object.defineProperty(drop, 'dataTransfer', { value: { getData: () => 'V-001' } })
    await act(async () => {
      target.dispatchEvent(drop)
      await new Promise((resolve) => setTimeout(resolve, 0))
    })

    expect(assign).toHaveBeenCalledWith('V-001', 'E2', 0)
    expect(host!.querySelector('.drop-card.done')?.textContent).toContain('Заявка отдана')
  })

  it('does not start the assignment while planning is busy', async () => {
    const assign = vi.fn(async () => ({ ok: true, text: 'Заявка отдана' }))
    mount(
      <Schedule
        scenario={scenario}
        plan={plan}
        now={null}
        nowLabel=""
        selectedOrder={null}
        selectedEngineer={null}
        changed={new Set()}
        unavailable={new Set()}
        busy
        previewing={false}
        onSelectOrder={noop}
        onGoToOrder={noop}
        onSelectEngineer={noop}
        onAssign={assign}
        draggingOrder="V-001"
        dragRows={carried}
      />,
    )
    await flush()

    const target = [...host!.querySelectorAll('.g-row')].find((row) => row.textContent?.includes('Инженер 2'))!
    const drop = new Event('drop', { bubbles: true, cancelable: true })
    Object.defineProperty(drop, 'dataTransfer', { value: { getData: () => 'V-001' } })
    await act(async () => {
      target.dispatchEvent(drop)
      await new Promise((resolve) => setTimeout(resolve, 0))
    })

    expect(assign).not.toHaveBeenCalled()
    expect(host!.querySelector('.drop-card')).toBeNull()
  })

  it.each([
    { engineer: 'Инженер 3', engineerId: 'E3', reason: 'Заявка не помещается в маршрут', feasible: false },
    { engineer: 'Инженер 2', engineerId: 'E2', reason: 'Инженер уже занят другой заявкой', feasible: true },
  ])('keeps the refusal visible after the drag ends for $engineer', async ({ engineer, engineerId, reason, feasible }) => {
    const assign = vi.fn(async () => ({ ok: false, text: reason }))
    const dragEnd = vi.fn()
    const schedule = (dragging: boolean) => (
      <Schedule
        scenario={scenario}
        plan={plan}
        now={null}
        nowLabel=""
        selectedOrder={null}
        selectedEngineer={null}
        changed={new Set()}
        unavailable={new Set()}
        busy={false}
        previewing={false}
        onSelectOrder={noop}
        onGoToOrder={noop}
        onSelectEngineer={noop}
        onAssign={assign}
        draggingOrder={dragging ? 'V-001' : null}
        onOrderDragEnd={dragEnd}
        dragRows={dragging ? carried : null}
      />
    )
    const box = mount(schedule(true))
    await flush()

    const target = [...box.querySelectorAll('.g-row')].find((row) => row.textContent?.includes(engineer))!
    const drop = new Event('drop', { bubbles: true, cancelable: true })
    Object.defineProperty(drop, 'dataTransfer', { value: { getData: () => 'V-001' } })
    await act(async () => target.dispatchEvent(drop))
    await act(async () => root!.render(schedule(false)))

    if (feasible) {
      expect(assign).toHaveBeenCalledTimes(1)
      expect(assign).toHaveBeenCalledWith('V-001', engineerId, 0)
      expect(dragEnd).toHaveBeenCalledTimes(1)
    } else {
      expect(assign).not.toHaveBeenCalled()
    }
    expect(box.querySelector('.drag-preview')).toBeNull()
    const feedback = box.querySelector('.drop-card.error[role="status"]')!
    expect(feedback.textContent).toContain(reason)
    expect(feedback.closest('.sched-gantt')).not.toBeNull()
    await act(async () => feedback.querySelector<HTMLButtonElement>('button')!.click())
    expect(box.querySelector('.drop-card')).toBeNull()
  })
})
