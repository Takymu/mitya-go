// @vitest-environment jsdom
import { act, createElement, useState, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { CompareFlow } from '../src/analysis/compare/CompareFlow'
import { UNPLACED, buildFlowModel, mostChanged, pairView } from '../src/analysis/compare/flow'
import { Inspector } from '../src/inspector/Inspector'
import type { Selection as EditorSelection } from '../src/kernel/types'
import { KERNEL_OFF } from '../src/kernel/useKernel'
import { EditorContext, type EditorContextValue } from '../src/shell/editor-context'
import type { Plan, Scenario } from '../src/types'
import { BASELINE } from '../src/useComparedPlans'

vi.mock('../src/api', () => ({
  api: {
    candidates: vi.fn(async () => []),
    nearest: vi.fn(async () => null),
    completion: vi.fn(async () => ({ completion: null, feedback: null })),
  },
}))

Element.prototype.scrollIntoView = () => undefined

function order(id: string, address: string, skill: string, priority: string, external: string) {
  return {
    id,
    external_id: external,
    address: `г. Москва, ${address}`,
    address_normalized: address,
    district: 'Центр',
    lat: 55.7,
    lon: 37.6,
    geocode_quality: 'exact',
    skill,
    work_type: 'Подключение',
    description: '',
    duration_min: 60,
    window_start: '10:00',
    window_end: '12:00',
    priority,
    priority_tier: 2,
    required_transport: null,
    attributes: {},
  }
}

const scenario = {
  id: 'demo',
  name: 'Демо',
  date: '2026-10-20',
  office: { address: 'Офис', lat: 55.7, lon: 37.6 },
  orders: [
    order('V-001', 'Улица 1', 'local', 'normal', 'Анна'),
    order('V-002', 'Улица 2', 'connection', 'normal', 'Борис'),
    order('V-003', 'Улица 3', 'emergency', 'normal', 'Борис'),
    order('V-004', 'Улица 4', 'emergency', 'urgent', 'Анна'),
    order('V-005', 'Улица 5', 'local', 'normal', 'Анна'),
    order('V-006', 'Улица 6', 'connection', 'normal', 'Борис'),
    order('V-007', 'Улица 7', 'local', 'normal', 'Вера'),
    order('V-008', 'Улица 8', 'connection', 'normal', 'Борис'),
  ],
  engineers: [
    { id: 'E1', name: 'Анна', skills: ['local'], transport: 'car', shift_start: '09:00', shift_end: '18:00', start: { address: 'Офис', lat: 55.7, lon: 37.6 } },
    { id: 'E2', name: 'Борис', skills: ['connection'], transport: 'car', shift_start: '09:00', shift_end: '18:00', start: { address: 'Офис', lat: 55.7, lon: 37.6 } },
    { id: 'E3', name: 'Вера', skills: ['local'], transport: 'car', shift_start: '09:00', shift_end: '18:00', start: { address: 'Офис', lat: 55.7, lon: 37.6 } },
  ],
  events: [],
  meta: { source: 'test', generator_seed: null, geocoder: 'test', notes: '' },
} as unknown as Scenario

function plan(id: string, routes: Record<string, string[]>, unassigned: string[] = [], starts: Record<string, string> = {}): Plan {
  const assigned = Object.values(routes).reduce((total, stops) => total + stops.length, 0)
  return {
    id,
    explanations: {},
    params: { variable_duration: false },
    metrics: {
      orders_total: assigned + unassigned.length,
      assigned,
      unassigned: unassigned.length,
      urgent_total: 1,
      urgent_assigned: 1,
      engineers_total: 3,
      engineers_used: Object.values(routes).filter((stops) => stops.length > 0).length,
      distance_total_km: 10,
      distance_per_order_km: 2.5,
      distance_by_engineer: { E1: 4, E2: 6, E3: 2 },
      travel_min_total: 30,
      work_min_total: 240,
      wait_min_total: 0,
      utilization_by_engineer: {},
      extra_engineers_needed: 0,
      late_risk: 0,
      rescheduled: 0,
      response_measured: 0,
      response_median_min: 0,
      response_max_min: 0,
      response_over_norm: 0,
    },
    routes: Object.entries(routes).map(([engineer_id, stops]) => ({
      engineer_id,
      distance_km: engineer_id === 'E1' ? 4 : engineer_id === 'E2' ? 6 : 2,
      travel_min: engineer_id === 'E1' ? 10 : 20,
      work_min: 120,
      wait_min: 0,
      end_time: '17:00',
      stops: stops.map((order_id, index) => ({
        order_id,
        seq: index + 1,
        travel_km: 1,
        travel_min: 5,
        arrival: '10:00',
        wait_min: 0,
        start: starts[order_id] ?? `1${index}:00`,
        finish: `1${index}:30`,
        locked: false,
        late_min: 0,
        departure: '09:55',
      })),
      break: null,
    })),
    unassigned: unassigned.map((order_id) => ({ order_id, reason_code: 'CAPACITY', reason: '', detail: '' })),
  } as unknown as Plan
}

const beforeRoutes = { E1: ['V-001', 'V-005', 'V-006'], E2: ['V-002', 'V-003'], E3: ['V-007'] }
const afterRoutes = { E1: ['V-001', 'V-002', 'V-007'], E2: ['V-003', 'V-004', 'V-006', 'V-008'], E3: [] }
const before = plan('p-a', beforeRoutes, ['V-004'], { 'V-001': '10:00', 'V-005': '10:30', 'V-006': '11:00' })
const after = plan('p-b', afterRoutes, [], { 'V-001': '11:00', 'V-002': '12:00', 'V-007': '13:00' })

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

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
})

const button = (box: HTMLElement, side: string, engineer: string) => box.querySelector<HTMLButtonElement>(`[data-side="${side}"][data-engineer="${engineer}"]`)!

describe('compare flow model', () => {
  it('keeps every band sum equal to the fixture count on both sides', () => {
    const model = buildFlowModel(before, after, scenario)
    const sum = (side: 'from' | 'to', id: string) => model.bands.filter((band) => band[side] === id).reduce((total, band) => total + band.orders.length, 0)

    for (const [id, stops] of Object.entries(beforeRoutes)) {
      expect(sum('from', id)).toBe(stops.length)
    }
    for (const [id, stops] of Object.entries(afterRoutes)) {
      expect(sum('to', id)).toBe(stops.length)
    }
    expect(sum('from', UNPLACED)).toBe(['V-004', 'V-008'].length)
    expect(sum('to', UNPLACED)).toBe(['V-005'].length)
    expect(model.sourceCount).toEqual({ E1: 3, E2: 2, E3: 1, [UNPLACED]: 2 })
    expect(model.targetCount).toEqual({ E1: 3, E2: 4, [UNPLACED]: 1 })
  })

  it('shows both directions and both plan states when two engineers exchange orders', () => {
    const model = buildFlowModel(before, after, scenario)
    const viewed = pairView(model, 'E1', 'E2')

    expect(viewed.sourceToTarget.map((order) => order.id)).toEqual(['V-006'])
    expect(viewed.targetToSource.map((order) => order.id)).toEqual(['V-002'])
    expect(viewed.sourceGained.map((order) => order.id)).toEqual(['V-007'])
    expect(viewed.sourceLost).toEqual([])
    expect(viewed.targetGained).toEqual([])
    expect(viewed.targetLost).toEqual([])
    expect(viewed.source).toMatchObject({ before: 3, after: 3 })
    expect(viewed.target).toMatchObject({ before: 2, after: 4 })
  })

  it('keeps orders that exist in only one plan and never in the other', () => {
    const model = buildFlowModel(before, after, scenario)
    const dropped = model.orders.find((order) => order.id === 'V-005')
    const placed = model.orders.find((order) => order.id === 'V-008')

    expect(before.unassigned.some((item) => item.order_id === 'V-005')).toBe(false)
    expect(after.unassigned.some((item) => item.order_id === 'V-008')).toBe(false)
    expect(dropped).toMatchObject({ from: 'E1', to: UNPLACED, changed: true })
    expect(placed).toMatchObject({ from: UNPLACED, to: 'E2', changed: true })
  })

  it('counts emergencies by priority as the validator does, not by skill', () => {
    const model = buildFlowModel(before, after, scenario)
    const boris = model.nodes.find((node) => node.id === 'E2')

    expect(boris).toMatchObject({ beforeEmergencies: 0, afterEmergencies: 1 })
    expect(model.totals.after.emergencies).toBe(1)
  })

  it('keeps the before and after start of a shifted visit with the same engineer', () => {
    const model = buildFlowModel(before, after, scenario)
    const shifted = model.orders.find((order) => order.id === 'V-001')

    expect(shifted).toMatchObject({ from: 'E1', to: 'E1', shifted: true, changed: true })
    expect(shifted?.before?.stop.start).toBe('10:00')
    expect(shifted?.after?.stop.start).toBe('11:00')
    expect(pairView(model, 'E1', 'E1').sourceShifted.map((order) => order.id)).toEqual(['V-001'])
  })

  it('reports no moves and no changes for two identical plans', () => {
    const model = buildFlowModel(before, before, scenario)

    expect(model.changed).toEqual([])
    expect(model.bands.filter((band) => band.from !== band.to)).toEqual([])
    expect(pairView(model, 'E1', 'E2').sourceToTarget).toEqual([])
    expect(pairView(model, 'E1', 'E2').targetToSource).toEqual([])
    expect(mostChanged(model)).toBeNull()
  })
})

function CompareHarness() {
  const [selection, setSelection] = useState<EditorSelection>({ orders: [], engineers: [] })
  const selectOrder = (id: string | null) => setSelection({ orders: id ? [id] : [], engineers: [] })
  const selectEngineer = (id: string | null) => setSelection({ orders: [], engineers: id ? [id] : [] })
  const shown = after
  const editor = {
    workspace: 'analysis',
    view: { workspacePlan: shown, workspaceScenario: scenario },
    plan: shown,
    dayId: scenario.date,
    kernel: KERNEL_OFF,
    kernelDayId: null,
    selection,
    selectOrder,
    selectEngineer,
    analysisPair: { a: shown.id, b: BASELINE },
    compared: { byId: { [shown.id]: { baseline: before, optimized: shown, scenario } }, request: () => undefined, clear: () => undefined },
    review: null,
    map: {
      selectedOrder: selection.orders[0] ?? null,
      selectedEngineer: selection.engineers[0] ?? null,
      selectOrder,
      selectEngineer,
      focusOrder: () => undefined,
      setCandidate: () => undefined,
    },
    changes: {},
    busy: false,
    now: null,
    actions: { changeSettings: () => undefined, assign: async () => ({ ok: true, text: '' }) },
  } as unknown as EditorContextValue

  return createElement(
    EditorContext.Provider,
    { value: editor },
    createElement(CompareFlow, {
      before: shown,
      after: before,
      scenario,
      beforeLabel: 'План A',
      afterLabel: 'План B',
      selectedOrder: selection.orders[0] ?? null,
      onSelectOrder: selectOrder,
      onSelectEngineers: () => undefined,
    }),
    createElement(Inspector),
  )
}

describe('compare flow view', () => {
  it('selects two engineers and shows both directions plus the shared engineer selection', () => {
    const onSelectOrder = vi.fn()
    const onSelectEngineers = vi.fn()
    const box = mount(
      createElement(CompareFlow, {
        before,
        after,
        scenario,
        beforeLabel: 'План A',
        afterLabel: 'План B',
        selectedOrder: null,
        onSelectOrder,
        onSelectEngineers,
      }),
    )

    act(() => button(box, 'source', 'E1').click())
    act(() => button(box, 'target', 'E2').click())

    expect(box.querySelector('.cf-pair-head')?.textContent).toContain('Анна')
    expect(box.querySelector('.cf-pair-head')?.textContent).toContain('Борис')
    expect(box.querySelector('[data-kind="moved"] dd')?.textContent).toBe('2')
    expect(button(box, 'source', 'E1').getAttribute('aria-pressed')).toBe('true')
    expect(button(box, 'target', 'E2').getAttribute('aria-pressed')).toBe('true')
    expect(onSelectEngineers).toHaveBeenLastCalledWith(['E1', 'E2'])

    const directions = [...box.querySelectorAll('[data-kind="moved"] h4, [data-kind="received"] h4')].map((head) => head.textContent)
    expect(directions[0]).toContain('Анна → Борис')
    expect(directions[1]).toContain('Борис → Анна')

    const movedOrder = box.querySelector<HTMLButtonElement>('[data-kind="moved"] .cf-order')!
    act(() => movedOrder.click())

    expect(onSelectOrder).toHaveBeenCalledWith('V-006')
    expect(movedOrder.getAttribute('aria-pressed')).toBe('true')
  })

  it('opens both plan states of a selected order in the shared inspector', async () => {
    const box = mount(createElement(CompareHarness))
    const pick = (id: string) => [...box.querySelectorAll<HTMLButtonElement>('.cf-order')].find((item) => item.textContent?.includes(id))!

    await act(async () => button(box, 'source', 'E2').click())
    await act(async () => button(box, 'target', UNPLACED).click())
    await act(async () => pick('V-008').click())
    expect(box.querySelector('.in-body')?.textContent).toContain('Снята с плана B')
    expect(box.querySelector('.in-body')?.textContent).toContain('План A')

    await act(async () => box.querySelector<HTMLButtonElement>('.cf-filters button')!.click())
    await act(async () => button(box, 'source', UNPLACED).click())
    await act(async () => button(box, 'target', 'E1').click())
    await act(async () => pick('V-005').click())
    expect(box.querySelector('.in-body')?.textContent).toContain('В плане A не была поставлена')
    expect(box.querySelector('.in-body')?.textContent).toContain('План B')
  })
})
