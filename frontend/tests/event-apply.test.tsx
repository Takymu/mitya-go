// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { DataContext } from '../src/data/hooks'
import { api } from '../src/api'
import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { kernelDisplay } from '../src/data/kernel-display'
import { kernelEvent } from '../src/day/kernel-events'
import { createDataStore, type Transport } from '../src/data/store'
import type { ReviewRequest } from '../src/useEventReview'
import { useEventApply } from '../src/useEventApply'
import type { usePlanState } from '../src/usePlanState'
import type { usePlanningRequests } from '../src/usePlanningRequests'
import type { useVariantPreviews } from '../src/useVariantPreviews'
import type { PlanEvent, ReplanResponse } from '../src/types'

const event: PlanEvent = { type: 'cancel_order', time: '12:00', order_id: 'V-009' }
const view = fixture('kernel.plan')
const display = kernelDisplay(view, null)!

let container: HTMLDivElement
let root: Root

function state(plan = display.plan) {
  return {
    planRef: { current: plan },
    historyRef: { current: [] },
    preEventRef: { current: null },
    variants: [],
    mine: null,
    setPlan: vi.fn(),
    setScenario: vi.fn(),
    setUndoPlanId: vi.fn(),
    setHistory: vi.fn(),
    setVariants: vi.fn(),
    setMine: vi.fn(),
    setEventRecords: vi.fn(),
  } as unknown as ReturnType<typeof usePlanState>
}

async function mount(options: {
  transport: Transport
  state: ReturnType<typeof usePlanState>
  requestEvent: ReturnType<typeof vi.fn>
  ask: ReturnType<typeof vi.fn>
  close: ReturnType<typeof vi.fn>
  kernel?: Parameters<typeof useEventApply>[0]['kernel']
  event?: PlanEvent
}) {
  let running: Promise<unknown> | null = null
  const previews = { setHoverVariant: vi.fn(), setVariantPlans: vi.fn() } as unknown as ReturnType<typeof useVariantPreviews>
  const requests = { requestEvent: options.requestEvent } as unknown as ReturnType<typeof usePlanningRequests>
  const review = { ask: options.ask, close: options.close } as unknown as Parameters<typeof useEventApply>[0]['eventReview']
  function Harness() {
    const apply = useEventApply({ state: options.state, previews, requests, eventReview: review, setError: vi.fn(), kernel: options.kernel })
    return <button type="button" onClick={() => { running = apply(options.event ?? event); void running.catch(() => undefined) }}>Добавить событие</button>
  }
  container = document.createElement('div')
  document.body.appendChild(container)
  root = createRoot(container)
  await act(async () => root.render(<DataContext.Provider value={createDataStore(options.transport)}><Harness /></DataContext.Provider>))
  await act(async () => container.querySelector('button')!.click())
  await act(async () => new Promise((resolve) => setTimeout(resolve, 0)))
  return () => running!
}

beforeEach(() => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
})

afterEach(() => {
  act(() => root?.unmount())
  container?.remove()
  vi.clearAllMocks()
})

it('maps each supported event to the kernel event schema', () => {
  expect(kernelEvent(event)).toMatchObject({ at: 720, kind: 'order-cancelled', data: { order_id: 'V-009' } })
  expect(kernelEvent({ type: 'engineer_unavailable', time: '12:15', engineer_id: 'E07' })).toMatchObject({
    at: 735, kind: 'engineer-unavailable', data: { engineer_id: 'E07' },
  })
  expect(kernelEvent({ type: 'engineer_delayed', time: '12:15', engineer_id: 'E07', minutes: 30 })).toMatchObject({
    at: 735, kind: 'engineer-delayed', data: { engineer_id: 'E07', minutes: 30 },
  })
  expect(kernelEvent({
    type: 'urgent_order', time: '14:07',
    order: { id: 'SOS-200', lat: 55.7, lon: 37.6, address: 'Объект', duration_min: 45, window_start: '14:07', window_end: '18:00' },
  })).toMatchObject({
    at: 847, kind: 'emergency-dispatch.urgent-order',
    data: { order_id: 'SOS-200', lat: 55.7, lon: 37.6, duration_min: 45, window_start: 847, window_end: 1080 },
  })
})

it('previews kernel event variants and selects only the accepted plan', async () => {
  let decide!: (id: string | null) => void
  const ask = vi.fn((_request: ReviewRequest) => new Promise<string | null>((resolve) => { decide = resolve }))
  const close = vi.fn()
  const selected = vi.fn()
  const command = vi.fn(async (call: Parameters<Transport['command']>[0]) => ({ seq: 5, day_id: view.day.id, plan_id: call.plan_id ?? null, version: 3, result: {} }))
  const startOperation = vi.fn(async () => ({
    id: 'op-1', kind: 'kernel.compute', actor: { kind: 'session' as const, id: 'test', subject: null },
    state: 'done' as const, progress: 1, message: null,
    result: JSON.stringify({ seq: 4, day_id: view.day.id, plan_id: 'p-event-a', version: 3, result: { plans: ['p-event-a', 'p-event-b'] } }),
  }))
  const transport: Transport = {
    ...fixtureTransport(), command, startOperation,
    async query<T>(name, args) {
      if (name === 'kernel.plan') {
        const next = structuredClone(view)
        next.plan = { ...view.plan!, id: String(args.plan_id), version: 3 }
        return next as T
      }
      return fixtureTransport().query<T>(name, args)
    },
  }
  const running = await mount({ transport, state: state(), requestEvent: vi.fn(), ask, close, kernel: { dayId: view.day.id, view, display, onAccepted: selected } })

  expect(startOperation).toHaveBeenCalledWith('kernel.compute', expect.objectContaining({
    day_id: view.day.id, plan_id: view.plan!.id, expected_version: view.plan!.version, at: 720,
    args: expect.objectContaining({ events: [expect.objectContaining({ kind: 'order-cancelled', data: { order_id: 'V-009' } })], variants: expect.any(Array) }),
  }))
  expect(ask.mock.calls[0][0].variants).toHaveLength(2)
  expect(command).not.toHaveBeenCalled()

  await act(async () => { decide('p-event-b'); await running() })

  expect(command).toHaveBeenCalledWith(expect.objectContaining({ name: 'kernel.select', plan_id: 'p-event-b', expected_version: 3 }))
  expect(selected).toHaveBeenCalledWith('p-event-b')
})

it('keeps the legacy event API and selection path', async () => {
  const select = vi.spyOn(api, 'select').mockResolvedValue(undefined)
  const requestEvent = vi.fn(async () => ({
    plan: display.plan,
    diff: { event, changed: [], added: [], removed: [], newly_assigned: [], newly_unassigned: [], routes_changed: [], locked_stops: 0, metrics_before: display.plan.metrics, metrics_after: display.plan.metrics },
    scenario: display.scenario,
    variants: [],
  }) as unknown as ReplanResponse)
  const ask = vi.fn(async () => display.plan.id)
  const close = vi.fn()
  const transport = fixtureTransport()
  const kernelCommand = vi.spyOn(transport, 'command')
  const getRunning = await mount({ transport, state: state(), requestEvent, ask, close })
  await act(async () => getRunning())

  expect(requestEvent).toHaveBeenCalledWith(display.plan, event)
  expect(ask).toHaveBeenCalled()
  expect(kernelCommand).not.toHaveBeenCalled()
  expect(select).toHaveBeenCalledWith(display.plan.id)
  expect(close).toHaveBeenCalled()
})

it('keeps the selected kernel plan when the dispatcher declines', async () => {
  const command = vi.fn(fixtureTransport().command)
  const transport: Transport = {
    ...fixtureTransport(), command,
    startOperation: async () => ({
      id: 'op-2', kind: 'kernel.compute', actor: { kind: 'session', id: 'test', subject: null },
      state: 'done', progress: 1, message: null,
      result: JSON.stringify({ seq: 4, day_id: view.day.id, plan_id: 'p-preview', version: 3, result: { plans: ['p-preview'] } }),
    }),
    async query<T>(name) {
      if (name === 'kernel.plan') {
        const next = structuredClone(view)
        next.plan = { ...view.plan!, id: 'p-preview', version: 3 }
        return next as T
      }
      return fixture(name)
    },
  }
  const selected = vi.fn()
  const ask = vi.fn(async () => null)
  const getRunning = await mount({ transport, state: state(), requestEvent: vi.fn(), ask, close: vi.fn(), kernel: { dayId: view.day.id, view, display, onAccepted: selected } })
  await act(async () => getRunning())

  expect(ask).toHaveBeenCalled()
  expect(command).not.toHaveBeenCalled()
  expect(selected).not.toHaveBeenCalled()
})

it('records an ordinary order with the kernel command before computing', async () => {
  const newOrder: PlanEvent = {
    type: 'new_order', time: '12:00',
    order: { id: 'NEW-100', lat: 55.7, lon: 37.6, address: 'Объект', district: 'Восток', priority: 'normal', window_start: '14:00', window_end: '16:00', duration_min: 60 },
  }
  const command = vi.fn(async (call: Parameters<Transport['command']>[0]) => ({ seq: 4, day_id: view.day.id, plan_id: call.plan_id ?? null, version: null, result: {} }))
  const startOperation = vi.fn(async () => ({
    id: 'op-3', kind: 'kernel.compute', actor: { kind: 'session' as const, id: 'test', subject: null },
    state: 'done' as const, progress: 1, message: null,
    result: JSON.stringify({ seq: 5, day_id: view.day.id, plan_id: 'p-preview', version: 3, result: { plans: ['p-preview'] } }),
  }))
  const transport: Transport = {
    ...fixtureTransport(), command, startOperation,
    async query<T>(name) {
      if (name === 'kernel.plan') {
        const next = structuredClone(view)
        next.plan = { ...view.plan!, id: 'p-preview', version: 3 }
        return next as T
      }
      return fixture(name)
    },
  }
  const getRunning = await mount({ transport, state: state(), requestEvent: vi.fn(), ask: vi.fn(async () => null), close: vi.fn(), kernel: { dayId: view.day.id, view, display, onAccepted: vi.fn() }, event: newOrder })
  await act(async () => getRunning())

  expect(command).toHaveBeenCalledWith(expect.objectContaining({ name: 'data-beeline.add-order', day_id: view.day.id, args: { event_id: 'ui.new.NEW-100', at: 720, order: newOrder.order } }))
  expect(startOperation).toHaveBeenCalledWith('kernel.compute', expect.objectContaining({ args: expect.objectContaining({ events: ['ui.new.NEW-100'] }) }))
})
