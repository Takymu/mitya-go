// @vitest-environment jsdom
import { act, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { JobPanel } from '../src/components/JobPanel'
import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { DataContext } from '../src/data/hooks'
import { createDataStore, type Transport } from '../src/data/store'
import type { EditorContextValue } from '../src/shell/editor-context'
import { EditorContext } from '../src/shell/editor-context'
import { NO_DAY_TAGS } from '../src/lists/use-day-tags'
import type { Committed, Operation } from '../src/kernel/types'
import type { Order, Plan, Scenario } from '../src/types'

const FACTORS = {
  factors: { id: 'V-001', floor: 5, elevator: true, entrances: 2, apartments: 60, wiring: 'ready', gigabit: false },
  source: 'manual',
  model: '1.1.0',
}
const DONE: Operation = {
  id: 'op-compute',
  kind: 'kernel.compute',
  actor: { kind: 'session', id: 's1', subject: null },
  state: 'done',
  progress: 1,
  message: null,
  result: JSON.stringify({ seq: 1, day_id: 'demo', plan_id: 'p-0103', version: 1, result: {} }),
}

function order(id: string): Order {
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
  } as Order
}

const scenario = {
  id: 'demo',
  name: 'Демо',
  date: '2026-08-17',
  office: { address: 'Офис', lat: 55.7, lon: 37.6 },
  orders: [order('V-001'), order('V-002')],
  engineers: [],
  events: [],
  meta: { source: 'test', generator_seed: null, geocoder: 'test', notes: '' },
} as unknown as Scenario

const plan = {
  id: 'p-0102',
  scenario_id: 'demo',
  kind: 'optimized',
  origin: 'solver',
  routes: [],
  unassigned: [],
  metrics: { assigned: 0, unassigned: 0, distance_total_km: 0, engineers_used: 0 },
  params: { variable_duration: false, plugins: [], settings: {} },
  explanations: {},
  route_explanations: {},
  plan_explanation: '',
} as unknown as Plan

const editor = { tags: NO_DAY_TAGS } as unknown as EditorContextValue

function transport(): Transport {
  return fixtureTransport({
    query: async <T,>(name: string) => {
      if (name === 'duration-variable.factors') {
        return FACTORS as T
      }
      if (name === 'kernel.plan') {
        return fixture('kernel.plan') as T
      }
      throw new Error(`unexpected query ${name}`)
    },
    command: async (call) =>
      ({
        seq: 1,
        day_id: call.day_id ?? 'demo',
        plan_id: call.plan_id ?? null,
        version: 3,
        result: {},
      }) as Committed,
    startOperation: async () => DONE,
  })
}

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

function change(input: HTMLInputElement, value: string) {
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
  act(() => {
    setter.call(input, value)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

function panel(store: ReturnType<typeof createDataStore>, orderId: string, officialWindow?: [string, string]) {
  return (
    <DataContext.Provider value={store}>
      <EditorContext.Provider value={editor}>
        <JobPanel
          plan={plan}
          scenario={scenario}
          orderId={orderId}
          change={null}
          busy={false}
          officialWindow={officialWindow}
          onGoToOrder={() => undefined}
          onSelectEngineer={() => undefined}
          onPreview={() => undefined}
          onAssign={async () => ({ ok: true, text: '' })}
        />
      </EditorContext.Provider>
    </DataContext.Provider>
  )
}

beforeEach(() => {
  window.history.replaceState(null, '', '/?day=demo&plan=p-0102')
  vi.stubGlobal('fetch', vi.fn(() => Promise.reject(new Error('offline'))))
})

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('factors operation state', () => {
  it('keeps the official customer window in the header when the effective window is narrower', async () => {
    const store = createDataStore(transport())
    const box = mount(panel(store, 'V-001', ['09:00', '18:00']))
    await flush()

    expect(box.querySelector('.fact b')?.textContent).toBe('09:00-18:00')
    expect(scenario.orders[0].window_start).toBe('10:00')
    expect(scenario.orders[0].window_end).toBe('12:00')
  })

  it('drops the finished draft notice when another order is opened', async () => {
    const store = createDataStore(transport())
    mount(panel(store, 'V-001'))
    await flush()

    change(host!.querySelector<HTMLInputElement>('input[aria-label="Этаж"]')!, '7')
    await act(async () => {
      host!.querySelector<HTMLButtonElement>('button[type=submit]')!.click()
      await new Promise((resolve) => setTimeout(resolve, 0))
    })
    await flush()
    expect(host!.textContent).toContain('Черновик плана готов')

    rerender(panel(store, 'V-002'))
    await flush()

    expect(host!.textContent).not.toContain('Черновик плана готов')
  })
})
