// @vitest-environment jsdom
import { act, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { DataContext } from '../src/data/hooks'
import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { kernelDisplay } from '../src/data/kernel-display'
import { kernelEventRecord } from '../src/day/kernel-events'
import { createDataStore, type Transport } from '../src/data/store'
import type { EventReview } from '../src/derive'
import { setLang, setServerDictionaries } from '../src/i18n/i18n'
import { KernelError } from '../src/kernel/client'
import type { DayView } from '../src/kernel/types'
import type { Kernel } from '../src/kernel/useKernel'
import { DayPanel } from '../src/day/DayPanel'
import { DecisionCard } from '../src/day/DecisionCard'
import { EditorContext, type EditorActions, type EditorContextValue } from '../src/shell/editor-context'
import type { Plan, Scenario, Variant } from '../src/types'

const LEGACY_DAY = 'demo'
const KERNEL_DAY = 'day-kernel'
const DRAFT_PLAN = 'p-drift'
const CURRENT_PLAN = 'p-0102'
const RESTARTED_DAY = 'day-restarted'

const DRIFT_DAY = {
  day_id: KERNEL_DAY,
  clock_s: 51_600,
  plan: { id: CURRENT_PLAN, version: 2 },
  drift: { plan: { id: DRAFT_PLAN, version: 3 }, reason: { key: 'kernel.drift.behind', params: { engineer: 'E1', minutes: 20 } } },
} as unknown as DayView

const KERNEL_ON: Kernel = { state: 'on', plugins: [], enabled: () => false }

function missing(key: string): KernelError {
  return new KernelError(422, { reasons: [{ key, params: {} }] })
}

function dayOf(args: unknown): string | null {
  return (args as { day_id?: string | null }).day_id ?? null
}

function draftView() {
  const view = structuredClone(fixture('kernel.plan'))
  view.day = { ...view.day, id: KERNEL_DAY }
  view.plan = { ...view.plan!, id: DRAFT_PLAN, version: 3 }
  return view
}

function draftPaths() {
  const paths = structuredClone(fixture('kernel.paths'))
  return { ...paths, plan: paths.plan === null ? null : { ...paths.plan, id: DRAFT_PLAN, version: 3 } }
}

function decisionTransport(): Transport {
  const base = fixtureTransport()
  return {
    ...base,
    async query<T>(name: string, args: Record<string, unknown>) {
      if (name === 'kernel.day') {
        if (dayOf(args) !== KERNEL_DAY) {
          throw missing('kernel.day.missing')
        }
        return DRIFT_DAY as T
      }
      if (name === 'kernel.plan') {
        if (dayOf(args) !== KERNEL_DAY) {
          throw missing('kernel.day.missing')
        }
        if ((args as { plan_id?: string }).plan_id === DRAFT_PLAN) {
          return draftView() as T
        }
        if ((args as { plan_id?: string }).plan_id === CURRENT_PLAN) {
          return fixture('kernel.plan') as T
        }
        throw missing('kernel.plan.missing')
      }
      if (name === 'kernel.paths') {
        if (dayOf(args) !== KERNEL_DAY) {
          throw missing('kernel.day.missing')
        }
        return draftPaths() as T
      }
      if (name === 'kernel.compare') {
        return fixture('kernel.compare') as T
      }
      return base.query(name, args)
    },
    async command(call) {
      if (call.day_id !== KERNEL_DAY && !(call.name === 'kernel.clock' && call.day_id === RESTARTED_DAY)) {
        throw missing('kernel.day.missing')
      }
      if (call.name === 'kernel.select' && call.plan_id !== DRAFT_PLAN) {
        throw missing('kernel.plan.missing')
      }
      if (call.name === 'kernel.restart') {
        return { seq: 1, day_id: RESTARTED_DAY, plan_id: null, version: null, result: {} }
      }
      return { seq: 1, day_id: KERNEL_DAY, plan_id: call.plan_id ?? null, version: null, result: {} }
    },
  }
}

const scenario = {
  id: 'demo',
  name: 'Демо',
  office: { address: 'Офис', lat: 55.7, lon: 37.6 },
  orders: [
    { id: 'V-1', work_type: 'Подключение', skill: 'local', priority: 'urgent', priority_tier: 1 },
    { id: 'V-2', work_type: 'Ремонт', skill: 'local', priority: 'normal', priority_tier: 3 },
  ],
  engineers: [{ id: 'E1', name: 'Иванов' }],
  events: [],
  meta: { source: 'test', generator_seed: null, geocoder: 'test', notes: '' },
} as unknown as Scenario

const stop = (order_id: string, start: string) => ({
  order_id,
  seq: 1,
  travel_km: 0,
  travel_min: 0,
  arrival: start,
  wait_min: 0,
  start,
  finish: start,
  locked: false,
  late_min: 0,
  departure: start,
})

const plan = (id: string, orders: string[], urgent_assigned: number, assigned: number) =>
  ({
    id,
    routes: [{ engineer_id: 'E1', stops: orders.map((order_id, index) => stop(order_id, `${10 + index}:00`)) }],
    unassigned: [],
    metrics: { urgent_assigned, assigned, orders_total: 2, engineers_used: 1, distance_total_km: 4 },
  }) as unknown as Plan

const before = plan('p-before', ['V-1', 'V-2'], 1, 2)
const recommended = plan('p-rec', ['V-1', 'V-2'], 2, 2)
const other = plan('p-other', ['V-2'], 1, 1)
;(other as unknown as { unassigned: unknown[] }).unassigned = [{ order_id: 'V-1', reason: 'нет свободного инженера', detail: 'нет свободного инженера' }]

const variant = (plan_id: string, key: Variant['key'], urgent_assigned: number, assigned: number): Variant => ({
  key,
  title: key,
  plan_id,
  metrics: { urgent_assigned, assigned, orders_total: 2, engineers_used: 1, distance_total_km: 4 } as Variant['metrics'],
})

const review: EventReview = {
  record: {
    event: { type: 'cancel_order', time: '10:00', order_id: 'V-2' },
    diff: {} as EventReview['record']['diff'],
    before,
    after: recommended,
    changes: { lateWindowStops: [] } as unknown as EventReview['record']['changes'],
  },
  scenario,
  decide: vi.fn(),
  variants: [variant('p-rec', 'balanced', 2, 2), variant('p-other', 'min_engineers', 1, 1)],
  recommended: 'p-rec',
  chosen: 'p-rec',
  dropsByPlan: { 'p-rec': [], 'p-other': ['V-1'] },
  changesByPlan: {},
  onChoose: vi.fn(),
  onPreview: vi.fn(),
  previewed: null,
}

const sim = {
  clock: 600,
  clockLabel: '10:00',
  playing: false,
  speed: 60,
  events: [],
  busy: false,
  resumeIn: null,
  setClock: vi.fn(),
  toggle: vi.fn(),
  reset: vi.fn(),
  add: vi.fn(),
  annotate: vi.fn(),
  setSpeed: vi.fn(),
  range: [600, 1200],
}

const openPlan = vi.fn(async () => undefined)
const setDay = vi.fn()
const setWorkspace = vi.fn()

function editor(overrides: Partial<EditorContextValue> = {}): EditorContextValue {
  return {
    dayId: LEGACY_DAY,
    kernelDayId: KERNEL_DAY,
    activePlanId: CURRENT_PLAN,
    kernel: KERNEL_ON,
    sim,
    review: null,
    setDay,
    setWorkspace,
    actions: { openPlan } as unknown as EditorActions,
    view: {
      workspacePlan: before,
      workspaceScenario: scenario,
      simView: { form: null, setForm: vi.fn(), setPicked: vi.fn(), states: {}, picked: null },
    },
    selectOrder: vi.fn(),
    selectEngineer: vi.fn(),
    openReviewDetails: vi.fn(),
    ...overrides,
  } as unknown as EditorContextValue
}

let container: HTMLDivElement
let root: Root

async function tick(times = 1) {
  for (let index = 0; index < times; index += 1) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0))
    })
  }
}

async function mount(value: EditorContextValue, node: ReactNode, transport: Transport = decisionTransport()) {
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  await act(async () => {
    root.render(
      <DataContext.Provider value={createDataStore(transport)}>
        <EditorContext.Provider value={value}>{node}</EditorContext.Provider>
      </DataContext.Provider>,
    )
  })
  await tick(6)
}

function button(text: string): HTMLButtonElement | undefined {
  return [...container.querySelectorAll('button')].find((found) => found.textContent?.includes(text))
}

async function press(text: string) {
  await act(async () => {
    button(text)?.dispatchEvent(new MouseEvent('click', { bubbles: true }))
    await new Promise((resolve) => setTimeout(resolve, 0))
  })
  await tick(2)
}

beforeEach(() => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  setLang('ru')
  setServerDictionaries({ ru: { kernel: { 'drift.behind': '{engineer} на {minutes} мин' } } })
})

afterEach(() => {
  act(() => root?.unmount())
  container?.remove()
  vi.clearAllMocks()
})

describe('automatic replanning', () => {
  it('shows the drift alert and opens the decision card for the draft', async () => {
    await mount(editor(), <DayPanel />)
    expect(container.textContent).toContain('План разошёлся с реальностью, готов новый вариант')
    expect(container.textContent).toContain('E1 на 20 мин')

    await press('План разошёлся с реальностью')

    expect(container.textContent).toContain('Принять вариант')
    expect(container.textContent).toContain('1 из 11 заявок переназначено')
    expect(button('Принять вариант')).toBeDefined()
  })

  it('accepts the draft with the kernel day id and opens it', async () => {
    const transport = decisionTransport()
    const command = vi.spyOn(transport, 'command')
    await mount(editor(), <DayPanel />, transport)
    await press('План разошёлся с реальностью')
    await press('Принять вариант')

    expect(command).toHaveBeenCalledWith(
      expect.objectContaining({ name: 'kernel.select', day_id: KERNEL_DAY, plan_id: DRAFT_PLAN, expected_version: 3 }),
    )
    expect(openPlan).toHaveBeenCalledWith(DRAFT_PLAN)
  })

  it('dismisses the draft without selecting it', async () => {
    const transport = decisionTransport()
    const command = vi.spyOn(transport, 'command')
    await mount(editor(), <DayPanel />, transport)
    await press('План разошёлся с реальностью')
    await press('Оставить прежний план')

    expect(command).not.toHaveBeenCalled()
    expect(container.textContent).not.toContain('Принять вариант')
  })
})

describe('event decision', () => {
  it('marks the recommended variant and lists what another variant loses', async () => {
    await mount(editor(), <DecisionCard review={review} alert={{ id: 'd', tone: 'decision', title: 'Нужно решение', text: 'Отмена' }} onPick={vi.fn()} />)

    const rows = [...container.querySelectorAll('.dy-variant')]
    expect(rows[0].textContent).toContain('Рекомендуем')
    expect(rows[0].querySelector('.dy-variant-why')?.textContent).toBe('На 1 аварию больше в плане')
    expect(rows[1].querySelector('.dy-variant-why')).toBeNull()
    expect(rows[1].textContent).not.toContain('Рекомендуем')
    expect(rows[1].textContent).toContain('Теряет 1 аварию')
    expect(rows[1].textContent).toContain('Снимает с плана')
  })

  it('asks before restarting the day and sends kernel.restart only after confirmation', async () => {
    const transport = decisionTransport()
    const command = vi.spyOn(transport, 'command')
    await mount(editor(), <DecisionCard review={review} alert={{ id: 'd', tone: 'decision', title: 'Нужно решение', text: 'Отмена' }} onPick={vi.fn()} />, transport)
    await press('Начать день заново')

    expect(command).not.toHaveBeenCalled()
    expect(container.textContent).toContain('Текущий ход будет потерян')

    await press('Начать заново')

    expect(command).toHaveBeenCalledWith(expect.objectContaining({ name: 'kernel.restart', day_id: KERNEL_DAY }))
  })

  it('switches to the returned day and resets the local day after a restart', async () => {
    const reject = vi.fn()
    const current = { ...review, decide: reject }
    await mount(editor(), <DecisionCard review={current} alert={{ id: 'd', tone: 'decision', title: 'Нужно решение', text: 'Отмена' }} onPick={vi.fn()} />)
    await press('Начать день заново')
    await press('Начать заново')

    expect(setDay).toHaveBeenCalledWith(RESTARTED_DAY)
    expect(setWorkspace).toHaveBeenCalledWith('day')
    expect(sim.reset).toHaveBeenCalledWith([], sim.range[0], [])
    expect(reject).toHaveBeenCalledWith(false)
  })

  it('keeps the pending decision and shows the reason when restart fails', async () => {
    const reject = vi.fn()
    const current = { ...review, decide: reject }
    const transport = decisionTransport()
    const failing: Transport = { ...transport, command: () => Promise.reject(new KernelError(409, { reasons: [{ key: 'kernel.restart.busy', params: {} }] })) }
    setServerDictionaries({ ru: { kernel: { 'drift.behind': '{engineer} на {minutes} мин', 'restart.busy': 'День уже перезапускается' } } })
    await mount(editor(), <DecisionCard review={current} alert={{ id: 'd', tone: 'decision', title: 'Нужно решение', text: 'Отмена' }} onPick={vi.fn()} />, failing)
    await press('Начать день заново')
    await press('Начать заново')

    expect(reject).not.toHaveBeenCalled()
    expect(container.querySelector('.dy-alert-text[role="alert"]')?.textContent).toContain('День уже перезапускается')
  })

  it('hides the restart action on a legacy plan', async () => {
    await mount(editor({ kernelDayId: null }), <DecisionCard review={review} alert={{ id: 'd', tone: 'decision', title: 'Нужно решение', text: 'Отмена' }} onPick={vi.fn()} />)

    expect(button('Начать день заново')).toBeUndefined()
  })

  it('does not warn of twelve hours of lateness when an emergency freezes a minute-based customer window', async () => {
    const view = fixture('kernel.plan')
    const visit = view.routes.E02.visits[0]
    const order = view.orders.find((order) => order.id === visit.order_id)!
    Object.assign(order, { window: { start: 660, end: 780 }, fields: { ...order.fields, window_start: 660, window_end: 780 } })
    Object.assign(visit, { arrive: 720, start: 720, finish: 750 })
    const before = kernelDisplay(view, null)!
    order.window = null
    visit.frozen = true
    const after = kernelDisplay(view, null)!
    const event = { type: 'urgent_order' as const, time: '11:00', order: { ...after.scenario.orders[0], id: 'SOS-FF' } }
    const record = kernelEventRecord(event, before.plan, after.plan)
    const current = { ...review, record, scenario: after.scenario, chosen: after.plan.id, variants: [], dropsByPlan: { [after.plan.id]: [] } }

    await mount(editor({ kernelDayId: null }), <DecisionCard review={current} alert={{ id: 'd', tone: 'decision', title: 'Нужно решение', text: 'Авария' }} onPick={vi.fn()} />)

    expect(container.querySelector('.dy-late')).toBeNull()
    expect(container.textContent).not.toContain('позже окна на 12 ч')
  })
})
