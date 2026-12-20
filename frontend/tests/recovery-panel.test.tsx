// @vitest-environment jsdom
import { act, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { registerCommand } from '../src/commands/registry'
import { useUndoCommand } from '../src/commands/undo'
import { useEdit } from '../src/data/useEdit'
import { NO_DAY_TAGS } from '../src/lists/use-day-tags'
import { DataContext, useKernelPlan } from '../src/data/hooks'
import { setServerDictionaries } from '../src/i18n/i18n'
import { createDataStore, type Transport } from '../src/data/store'
import { KernelError, type CommandInput } from '../src/kernel/client'
import type { CompareView, DayView, Message, PlanView, Visit, VisitChange } from '../src/kernel/types'
import { RecoveryPanel } from '../src/plugins/recommendations/RecoveryPanel'
import type { SlotProps } from '../src/slots/types'

const DAY = 'day-kernel-0102'

const SLOT_PROPS: SlotProps = {
  dayId: DAY,
  planId: 'p-0102',
  planVersion: 2,
  selection: { orders: [], engineers: [] },
  at: 840,
  workspace: 'planning',
}

function withUnassigned(view: PlanView, ids: string[]): PlanView {
  return { ...view, unassigned: ids.map((order_id) => ({ order_id, reason: null })) }
}

function visit(orderId: string, start: number): Visit {
  return {
    order_id: orderId,
    depart: start - 10,
    arrive: start - 5,
    start,
    finish: start + 30,
    travel_min: 10,
    travel_m: 1000,
    frozen: false,
    finished: false,
  }
}

function change(orderId: string, kind: VisitChange['kind'], from: number | null, to: number | null): VisitChange {
  return {
    order_id: orderId,
    kind,
    source: from === null ? null : 'E02',
    target: to === null ? null : kind === 'shifted' ? 'E02' : 'E10',
    before: from === null ? null : visit(orderId, from),
    after: to === null ? null : visit(orderId, to),
  }
}

function compare(...visits: VisitChange[]): CompareView {
  return { visits } as unknown as CompareView
}

const CANDIDATES: {
  engineer_id: string
  feasible: boolean
  position: number | null
  start: number | null
  added_m: number | null
  reason: Message | null
}[] = [
  { engineer_id: 'E07', feasible: false, position: null, start: null, added_m: null, reason: { key: 'time-windows.no-slot', params: {} } },
  { engineer_id: 'E10', feasible: true, position: 2, start: 726, added_m: 3400, reason: null },
]

const TODAY = {
  available: true,
  options: [
    { window: [720, 840], engineer_id: 'E02', start: 726, added_m: 3400 },
    { window: [960, 1080], engineer_id: 'E07', start: 964, added_m: 5200 },
  ],
}

const TOMORROW = { available: false, message: { key: 'recommendations.today.none', params: {} } }

interface FakeOptions {
  visits?: VisitChange[]
  parentUnassigned?: string[]
  nearest?: Record<string, unknown>
  dayEvents?: DayView['events']
  ancestors?: PlanView[]
  interrupted?: string[]
  selectedOrders?: string[]
  candidates?: typeof CANDIDATES
}

function fake({ visits = [], parentUnassigned = [], nearest = TODAY, dayEvents = [], ancestors = [], interrupted = [], selectedOrders = [], candidates = CANDIDATES }: FakeOptions = {}) {
  const base = fixture('kernel.plan')
  base.day.id = DAY
  base.plan!.day_id = DAY
  const current: PlanView = {
    ...base,
    plan: base.plan && { ...base.plan, id: 'p-0102', version: 2, parent_id: 'p-0101', routes: {} },
    routes: {},
    unassigned: [],
  }
  const parent = withUnassigned({ ...structuredClone(current), plan: current.plan && { ...current.plan, id: 'p-0101', version: 1, parent_id: ancestors[ancestors.length - 1]?.plan?.id ?? null, routes: {} } }, parentUnassigned)
  for (const item of visits) {
    if (item.before) {
      place(parent, item.source!, item.before)
    }
    if (item.after) {
      place(current, item.target!, item.after)
    } else {
      current.unassigned.push({ order_id: item.order_id, reason: null })
    }
  }
  const day: DayView = { ...fixture('kernel.day'), day_id: DAY, plan: { id: 'p-0102', version: 2 }, pool: [...new Set([...visits.map((item) => item.order_id), ...interrupted])], actual: {}, events: dayEvents }
  for (const id of interrupted) {
    day.actual.E02 ??= { ...fixture('kernel.plan').routes.E02, visits: [] }
    day.actual.E02.visits.push(visit(id, 700))
  }
  const selected = { ...structuredClone(current), plan: current.plan && { ...current.plan, id: 'selected', routes: { E07: selectedOrders } } }
  if (selectedOrders.length > 0) day.plan = { id: 'selected', version: 2 }
  const plans = new Map([parent, current, selected, ...ancestors].map((view) => [view.plan!.id, view]))
  const commands: CommandInput[] = []
  const queries: Array<{ name: string; args: Record<string, unknown> }> = []
  const failures = new Map<string, number>()
  const waiting = new Map<string, Promise<void>>()
  const state = { rejection: 0, rejectionName: '' }
  let previous: { current: PlanView; day: DayView } | null = null
  const transport: Transport = fixtureTransport({
    query: (async <T,>(name: string, args: Record<string, unknown>) => {
      queries.push({ name, args })
      if (args.day_id !== undefined && args.day_id !== DAY) throw new Error('unknown day')
      if (args.plan_id != null && !plans.has(String(args.plan_id))) throw new Error('unknown plan')
      await waiting.get(name)
      const failureKey = failures.has(`${name}:${args.plan_id}`) ? `${name}:${args.plan_id}` : name
      const remaining = failures.get(failureKey) ?? 0
      if (remaining > 0) {
        failures.set(failureKey, remaining - 1)
        throw new KernelError(503)
      }
      if (name === 'kernel.plan') return structuredClone(plans.get(String(args.plan_id ?? day.plan!.id))) as T
      if (name === 'kernel.compare') {
        const before = plans.get(String(args.a))
        const after = plans.get(String(args.b))
        if (!before || !after) throw new Error('unknown comparison plan')
        return comparison(before, after) as T
      }
      if (name === 'kernel.day') return structuredClone(day) as T
      if (name === 'reachability.candidates') return candidates as T
      if (name === 'recommendations.nearest') {
        return (eligible(String(args.order_id)) ? nearest : { available: false, message: { key: 'recommendations.not-displaced', params: {} } }) as T
      }
      throw new Error(`unknown query ${name}`)
    }) as Transport['query'],
    command: async (call) => {
      if (call.day_id !== DAY || call.plan_id !== 'p-0102') throw new Error('unknown command context')
      commands.push(call)
      if (state.rejection && (state.rejectionName === '' || state.rejectionName === call.name)) {
        current.plan!.version += 1
        const status = state.rejection
        state.rejection = 0
        throw new KernelError(status, { reasons: [{ key: 'ui.recovery.today.failed', params: {} }] })
      }
      if (call.expected_version !== current.plan!.version) throw new KernelError(409)
      if (call.name === 'kernel.undo') {
        if (!previous) throw new KernelError(422)
        Object.assign(current, previous.current)
        Object.assign(day, previous.day)
        previous = null
      } else {
        previous = { current: structuredClone(current), day: structuredClone(day) }
        const id = String(call.args?.order_id)
        if (call.name.startsWith('recommendations.') && !eligible(id)) throw new KernelError(422)
        if (call.name === 'recommendations.tomorrow') {
          day.events.push({ id: `recommendations.postpone.${id}`, at: 840, kind: 'order-postponed', data: { order_id: id, until: 1440 } })
          day.pool = day.pool.filter((orderId) => orderId !== id)
        } else if (call.name === 'manual-edit.move' || call.name === 'recommendations.today') {
          const engineer = String(call.args?.engineer_id ?? 'E10')
          for (const [owner, ids] of Object.entries(current.plan!.routes)) {
            current.plan!.routes[owner] = ids.filter((orderId) => orderId !== id)
            current.routes[owner].visits = current.routes[owner].visits.filter((item) => item.order_id !== id)
          }
          place(current, engineer, visit(id, 960))
          current.unassigned = current.unassigned.filter((item) => item.order_id !== id)
        } else if (call.name !== 'customer-confirmation.confirm') throw new Error(`unknown command ${call.name}`)
      }
      current.plan!.version += 1
      current.undo = previous ? { seq: commands.length, action: call.name, reverts: null, at: '2026-08-17T11:00:00Z', actor: { kind: 'session', id: 'test', subject: null } } : null
      return { seq: commands.length, day_id: DAY, plan_id: 'p-0102', version: current.plan!.version, result: {} }
    },
  })
  function eligible(id: string) {
    return day.pool.includes(id) && ![current, selectedOrders.length > 0 ? selected : current].some((view) => Object.values(view.plan!.routes).flat().includes(id))
  }

  return { store: createDataStore(transport), transport, commands, queries, current, parent, day, failures, waiting, state }
}

function place(view: PlanView, engineer: string, item: Visit) {
  view.plan!.routes[engineer] ??= []
  view.plan!.routes[engineer].push(item.order_id)
  view.routes[engineer] ??= { ...fixture('kernel.plan').routes.E02, engineer_id: engineer, visits: [] }
  view.routes[engineer].visits.push(item)
}

function comparison(before: PlanView, after: PlanView): CompareView {
  const visits: VisitChange[] = []
  for (const [source, route] of Object.entries(before.routes)) {
    for (const item of route.visits) {
      const target = Object.entries(after.routes).find(([, row]) => row.visits.some((next) => next.order_id === item.order_id))
      const next = target?.[1].visits.find((row) => row.order_id === item.order_id) ?? null
      if (!next || target![0] !== source || next.start !== item.start) {
        visits.push({ order_id: item.order_id, kind: !next ? 'dropped' : target![0] !== source ? 'moved' : 'shifted', source, target: target?.[0] ?? null, before: item, after: next })
      }
    }
  }
  return compare(...visits)
}

let root: Root | null = null
let host: HTMLElement | null = null

function mount(store: ReturnType<typeof createDataStore>, element: ReactNode = <RecoveryPanel {...SLOT_PROPS} />): HTMLElement {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  act(() => root!.render(<DataContext.Provider value={store}>{element}</DataContext.Provider>))
  return host
}

async function flush(times = 3) {
  for (let index = 0; index < times; index += 1) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0))
    })
  }
}

function row(box: HTMLElement, orderId: string): HTMLElement {
  const found = [...box.querySelectorAll<HTMLElement>('.rc-order')].find((item) => item.textContent?.includes(orderId))
  if (found === undefined) {
    throw new Error(`no row for ${orderId}`)
  }
  return found
}

function button(scope: HTMLElement, text: string): HTMLButtonElement {
  const found = [...scope.querySelectorAll<HTMLButtonElement>('button')].find((item) => item.textContent?.includes(text))
  if (found === undefined) {
    throw new Error(`no button ${text}`)
  }
  return found
}

async function click(target: HTMLElement) {
  await act(async () => {
    target.click()
    await new Promise((resolve) => setTimeout(resolve, 0))
  })
}

beforeEach(() => {
  window.history.replaceState(null, '', '/?day=demo&plan=p-0102')
  setServerDictionaries({ ru: { recommendations: { 'today.none': 'Сегодня свободного окна без сдвига других клиентов нет' } } })
})

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
  vi.restoreAllMocks()
})

describe('recovery panel', () => {
  it('opens the shifted and postponed order menus from the focused row and dispatches its exact id', async () => {
    const { store } = fake({
      visits: [change('V-038', 'shifted', 900, 930)],
      dayEvents: [{ id: 'recommendations.postpone.V-039', at: 900, kind: 'order-postponed', data: { order_id: 'V-039', until: 1440 } }],
    })
    const show = vi.fn()
    const release = registerCommand({ id: 'object.order.map', title: 'map', run: show })
    const box = mount(store)
    await flush()

    try {
      for (const [selector, id, key] of [['.rc-order', 'V-038', 'F10'], ['.rc-queue li', 'V-039', 'ContextMenu']]) {
        const target = box.querySelector<HTMLElement>(selector)!
        expect(target.dataset.contextId).toBe(id)
        target.focus()
        await act(async () => target.dispatchEvent(new KeyboardEvent('keydown', { key, shiftKey: key === 'F10', bubbles: true, cancelable: true })))
        const menu = document.querySelector<HTMLElement>('[role="menu"]')!
        expect([...menu.querySelectorAll('button')].map((item) => item.textContent)).toEqual(['Открыть карточку', 'Показать на карте', 'Передать…', 'Закрепить', 'Снять с плана', 'Метки…', 'Копировать номер'])
        await click(button(menu, 'Показать на карте'))
        expect(show).toHaveBeenLastCalledWith(id)
        expect(document.querySelector('[role="menu"]')).toBeNull()
        expect(document.activeElement).toBe(target)
      }
    } finally {
      act(() => release())
    }
  })

  it('lists the affected orders from a comparison', async () => {
    const { store } = fake({
      visits: [change('V-002', 'dropped', 780, null), change('V-038', 'shifted', 900, 930), change('V-010', 'moved', 960, 960)],
      parentUnassigned: ['V-010'],
    })

    const box = mount(store)
    await flush()

    expect(box.textContent).toContain('V-002')
    expect(box.textContent).toContain('V-038')
    expect(box.textContent).not.toContain('V-010')
    expect(box.textContent).toContain('2 заявки')
  })

  it('sends the another-engineer command from the best feasible candidate', async () => {
    const { store, commands, current } = fake({ visits: [change('V-002', 'dropped', 780, null)] })

    const box = mount(store)
    await flush()
    await click(button(row(box, 'V-002'), 'Варианты'))
    await flush()
    await click(button(row(box, 'V-002'), 'Назначить'))
    await flush()

    expect(commands).toHaveLength(1)
    expect(Object.values(current.plan!.routes).flat()).toContain('V-002')
    expect(row(box, 'V-002').querySelector('input[type=checkbox]')).toBeNull()
    expect(commands[0]).toMatchObject({
      name: 'manual-edit.move',
      day_id: DAY,
      plan_id: 'p-0102',
      expected_version: 2,
      args: { order_id: 'V-002', engineer_id: 'E10', position: 'best' },
    })
  })

  it('needs the agreed mark before applying a window today', async () => {
    const { store, commands } = fake({ visits: [change('V-002', 'dropped', 780, null)] })

    const box = mount(store)
    await flush()
    await click(button(row(box, 'V-002'), 'Варианты'))
    await flush()
    const order = row(box, 'V-002')
    const apply = button(order, 'Применить')
    expect(apply.disabled).toBe(true)

    await click(order.querySelectorAll<HTMLInputElement>('input[type=radio]')[1])
    await click(order.querySelector<HTMLInputElement>('input[type=checkbox]')!)
    expect(apply.disabled).toBe(false)
    await click(apply)
    await flush()

    expect(commands).toHaveLength(2)
    expect(row(box, 'V-002').querySelector('input[type=checkbox]')).toBeNull()
    expect(commands[0]).toMatchObject({
      name: 'recommendations.today',
      day_id: DAY,
      plan_id: 'p-0102',
      expected_version: 2,
      args: { order_id: 'V-002', window: [960, 1080], agreed: true },
    })
    expect(commands[1]).toMatchObject({
      name: 'customer-confirmation.confirm',
      day_id: DAY,
      plan_id: 'p-0102',
      expected_version: 3,
      args: { order_id: 'V-002', at_min: 964 },
    })
  })

  it.each(['recommendations.today', 'customer-confirmation.confirm'])('shows a refusal from %s during an agreed move today', async (name) => {
    const { store, commands, state } = fake({ visits: [change('V-002', 'dropped', 780, null)] })
    const box = mount(store)
    await flush()
    await click(button(row(box, 'V-002'), 'Варианты'))
    await flush()
    await click(row(box, 'V-002').querySelector<HTMLInputElement>('input[type=checkbox]')!)
    state.rejection = 422
    state.rejectionName = name
    await click(button(row(box, 'V-002'), 'Применить'))
    await flush()

    expect(commands.map((call) => call.name)).toEqual(name === 'recommendations.today' ? [name] : ['recommendations.today', name])
    expect(box.querySelector('[role=alert]')?.textContent).toContain('Не удалось подобрать')
  })

  it('moves an order to tomorrow with the next date when no window is free', async () => {
    const { store, commands } = fake({ visits: [change('V-002', 'dropped', 780, null)], nearest: TOMORROW })

    const box = mount(store)
    await flush()
    await click(button(row(box, 'V-002'), 'Варианты'))
    await flush()
    const order = row(box, 'V-002')
    expect(order.textContent).toContain('Сегодня свободного окна без сдвига других клиентов нет')
    expect(order.textContent).toContain('Перенести на 18 августа 2026')

    await click(order.querySelector<HTMLInputElement>('input[type=checkbox]')!)
    await click(button(order, 'Перенести на'))
    await flush()

    expect(commands).toHaveLength(1)
    expect(box.querySelectorAll('.rc-order')).toHaveLength(0)
    expect(box.querySelector('.rc-queue')?.textContent).toContain('V-002')
    expect(commands[0]).toMatchObject({
      name: 'recommendations.tomorrow',
      day_id: DAY,
      plan_id: 'p-0102',
      expected_version: 2,
      args: { order_id: 'V-002', agreed: true },
    })
  })

  it('shows the postponed queue with the next date', async () => {
    const { store } = fake({
      dayEvents: [
        { id: 'recommendations.postpone.V-039', at: 900, kind: 'order-postponed', data: { order_id: 'V-039', until: 1440 } },
      ],
    })

    const box = mount(store)
    await flush()

    expect(box.textContent).toContain('Очередь на 18 августа 2026')
    expect(box.textContent).toContain('V-039')
  })

  it('shows an empty state', async () => {
    const { store } = fake()

    const box = mount(store)
    await flush()

    expect(box.textContent).toContain('Сдвинутых заявок нет.')
  })
})

function RecoveryUndo() {
  const view = useKernelPlan(DAY, SLOT_PROPS.planId)
  const edit = useEdit({ day_id: DAY, plan_id: SLOT_PROPS.planId })
  useUndoCommand({ tags: NO_DAY_TAGS, routeUndo: async () => undefined, routeEnabled: false, busy: edit.state === 'sending', kernelOwned: true, kernelReady: view.state === 'ready', kernelAvailable: view.data?.undo != null, kernelUndo: () => edit.run({ name: 'kernel.undo' }) })
  return <RecoveryPanel {...SLOT_PROPS} />
}

describe('recovery state and eligibility', () => {
  it('uses explicit kernel ids even with an unrelated legacy URL', async () => {
    const { store, commands, queries } = fake({ visits: [change('V-002', 'dropped', 780, null)] })
    window.history.replaceState(null, '', '/?day=legacy-day&plan=legacy-plan')
    const box = mount(store)
    await flush()
    await click(button(row(box, 'V-002'), 'Варианты'))
    await flush()
    await click(button(row(box, 'V-002'), 'Назначить'))
    await flush()
    expect(commands[0]).toMatchObject({ day_id: DAY, plan_id: 'p-0102' })
    expect(queries.every(({ args }) => args.day_id === undefined || args.day_id === DAY)).toBe(true)
  })

  it('excludes the current holder and keeps assigned orders out of today and tomorrow recovery', async () => {
    const { store, commands, current, queries } = fake({
      visits: [change('V-002', 'moved', 780, 780)],
      candidates: [{ ...CANDIDATES[1], engineer_id: 'E10', added_m: 0 }, { ...CANDIDATES[1], engineer_id: 'E07' }],
    })
    const box = mount(store)
    await flush()
    await click(button(row(box, 'V-002'), 'Варианты'))
    await flush()
    expect(row(box, 'V-002').textContent).not.toContain('Перенести на')
    expect(row(box, 'V-002').textContent).not.toContain('Ближайшее окно')
    expect(queries.some(({ name }) => name === 'recommendations.nearest')).toBe(false)
    await click(button(row(box, 'V-002'), 'Назначить'))
    await flush()
    expect(commands[0].args?.engineer_id).toBe('E07')
    expect(current.plan!.routes.E07).toContain('V-002')
    expect(current.plan!.routes.E10).not.toContain('V-002')
  })

  it('keeps an order assigned in the selected plan out of rescheduling', async () => {
    const { store } = fake({ visits: [change('V-002', 'dropped', 780, null)], selectedOrders: ['V-002'] })
    const box = mount(store)
    await flush()
    await click(button(row(box, 'V-002'), 'Варианты'))
    await flush()
    expect(row(box, 'V-002').textContent).not.toContain('Перенести на')
  })

  it('keeps unresolved earlier losses and newly introduced losses across the full lineage', async () => {
    const oldest = structuredClone(fixture('kernel.plan'))
    oldest.day.id = DAY
    oldest.plan = { ...oldest.plan!, id: 'original', day_id: DAY, parent_id: null, routes: {} }
    oldest.routes = {}
    oldest.unassigned = [{ order_id: 'backlog', reason: null }]
    place(oldest, 'E02', visit('S-A', 700))
    place(oldest, 'E02', visit('S-B', 760))
    const { store, day } = fake({ visits: [change('U-1', 'dropped', 800, null)], parentUnassigned: ['S-A', 'S-B', 'backlog'], ancestors: [oldest] })
    day.pool.push('S-A', 'S-B', 'backlog')
    const box = mount(store)
    await flush(6)
    expect([...box.querySelectorAll('.rc-order-id')].map((node) => node.textContent)).toEqual(['S-A', 'S-B', 'U-1'])
  })

  it('includes a Real-mode interruption without a parent-plan change and clears later completed attempts', async () => {
    const { store, current, day } = fake({ interrupted: ['V-002'] })
    current.plan!.parent_id = null
    const box = mount(store)
    await flush()
    expect(row(box, 'V-002').textContent).toContain('Выезд прерван')
    day.actual.E02.visits.push({ ...visit('V-002', 900), frozen: true, finished: true })
    act(() => store.invalidate())
    await flush()
    expect(box.querySelector('.rc-order')).toBeNull()
    expect(box.textContent).toContain('Сдвинутых заявок нет')
  })

  it('reconciles tomorrow with the actionable list after a fresh store reload', async () => {
    const { store, transport } = fake({ visits: [change('V-002', 'dropped', 780, null)] })
    const box = mount(store)
    await flush()
    await click(button(row(box, 'V-002'), 'Варианты'))
    await flush()
    await click(row(box, 'V-002').querySelector<HTMLInputElement>('input[type=checkbox]')!)
    await click(button(row(box, 'V-002'), 'Перенести на'))
    await flush()
    await act(async () => root!.render(<DataContext.Provider value={createDataStore(transport)}><RecoveryPanel {...SLOT_PROPS} /></DataContext.Provider>))
    await flush()
    expect(box.querySelector('.rc-order')).toBeNull()
    expect(box.querySelectorAll('.rc-queue li')).toHaveLength(1)
  })

  it.each([409, 422])('refreshes version and data before retrying a rejected %s command', async (status) => {
    const { store, commands, state } = fake({ visits: [change('V-002', 'dropped', 780, null)] })
    const box = mount(store)
    await flush()
    await click(button(row(box, 'V-002'), 'Варианты'))
    await flush()
    await click(row(box, 'V-002').querySelector<HTMLInputElement>('input[type=checkbox]')!)
    state.rejection = status
    await click(button(row(box, 'V-002'), 'Перенести на'))
    await flush()
    expect(box.querySelector('[role=alert]')?.textContent).toContain('Не удалось подобрать')
    expect(box.querySelector('.rc-queue')).toBeNull()
    await click(button(box.querySelector<HTMLElement>('[role=alert]')!, 'Обновить'))
    await flush()
    await click(button(row(box, 'V-002'), 'Варианты'))
    await flush()
    await click(row(box, 'V-002').querySelector<HTMLInputElement>('input[type=checkbox]')!)
    await click(button(row(box, 'V-002'), 'Перенести на'))
    await flush()
    expect(commands.map((call) => call.expected_version)).toEqual([2, 3])
    expect(box.querySelector('.rc-order')).toBeNull()
    expect(box.querySelector('.rc-queue')).not.toBeNull()
  })

  it('undoes recovery through the single command registry keyboard listener', async () => {
    const listener = vi.spyOn(window, 'addEventListener')
    const removed = vi.spyOn(window, 'removeEventListener')
    const { store, commands } = fake({ visits: [change('V-002', 'dropped', 780, null)] })
    const box = mount(store, <RecoveryUndo />)
    await flush()
    await click(button(row(box, 'V-002'), 'Варианты'))
    await flush()
    await click(row(box, 'V-002').querySelector<HTMLInputElement>('input[type=checkbox]')!)
    await click(button(row(box, 'V-002'), 'Перенести на'))
    await flush()
    expect(box.querySelector('.rc-order')).toBeNull()
    await act(async () => { window.dispatchEvent(new KeyboardEvent('keydown', { code: 'KeyZ', ctrlKey: true, bubbles: true, cancelable: true })) })
    await flush()
    expect(commands.map((call) => call.name)).toEqual(['recommendations.tomorrow', 'kernel.undo'])
    expect(box.querySelector('.rc-queue')).toBeNull()
    expect(row(box, 'V-002')).not.toBeNull()
    const addedKeys = listener.mock.calls.filter(([name]) => name === 'keydown')
    const removedKeys = removed.mock.calls.filter(([name]) => name === 'keydown')
    expect(new Set(addedKeys.map(([, callback]) => callback)).size).toBe(1)
    expect(addedKeys.length - removedKeys.length).toBe(1)
  })
})

describe('recovery reads', () => {
  it.each([
    ['kernel.plan', 'Не удалось загрузить план'],
    ['kernel.plan:p-0101', 'Не удалось загрузить исходный план'],
    ['kernel.compare', 'Не удалось загрузить изменения плана'],
    ['kernel.day', 'Не удалось загрузить события дня'],
  ])('shows and retries %s failures without claiming an empty list', async (name, message) => {
    const { store, failures } = fake({ visits: [change('V-002', 'dropped', 780, null)] })
    failures.set(name, 1)
    const box = mount(store)
    await flush()
    expect(box.textContent).toContain(message)
    expect(box.textContent).not.toContain('Сдвинутых заявок нет')
    await click(button(box, 'Обновить'))
    await flush(5)
    expect(row(box, 'V-002')).not.toBeNull()
  })

  it('distinguishes loading and failed candidates from no feasible engineer, with retry', async () => {
    const { store, waiting, failures } = fake({ visits: [change('V-002', 'dropped', 780, null)] })
    let resolve!: () => void
    waiting.set('reachability.candidates', new Promise<void>((done) => { resolve = done }))
    failures.set('reachability.candidates', 1)
    const box = mount(store)
    await flush()
    await click(button(row(box, 'V-002'), 'Варианты'))
    await flush()
    expect(box.textContent).toContain('Загружаем инженеров')
    expect(box.textContent).not.toContain('Свободного инженера в исходном окне нет')
    await act(async () => resolve())
    await flush()
    expect(box.textContent).toContain('Не удалось загрузить инженеров')
    await click(button(row(box, 'V-002'), 'Обновить'))
    await flush()
    expect(button(row(box, 'V-002'), 'Назначить').disabled).toBe(false)
  })

  it('retries failed windows and keeps tomorrow disabled until eligibility is known', async () => {
    const { store, failures } = fake({ visits: [change('V-002', 'dropped', 780, null)] })
    failures.set('recommendations.nearest', 1)
    const box = mount(store)
    await flush()
    await click(button(row(box, 'V-002'), 'Варианты'))
    await flush()
    await click(row(box, 'V-002').querySelector<HTMLInputElement>('input[type=checkbox]')!)
    expect(button(row(box, 'V-002'), 'Перенести на').disabled).toBe(true)
    expect(box.textContent).toContain('Не удалось загрузить окна сегодня')
    await click(button(row(box, 'V-002'), 'Обновить'))
    await flush()
    expect(row(box, 'V-002').querySelectorAll('input[type=radio]')).toHaveLength(2)
  })
})
