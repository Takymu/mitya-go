// @vitest-environment jsdom
import { act, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { KernelFactors } from '../src/components/KernelFactors'
import { DataContext } from '../src/data/hooks'
import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { createDataStore, type Transport } from '../src/data/store'
import type { Committed, Operation } from '../src/kernel/types'

const FACTORS = {
  factors: { id: 'V-001', floor: 5, elevator: true, entrances: 2, apartments: 60, wiring: 'ready', gigabit: false },
  source: 'manual',
  model: '1.1.0',
}
const MID_PLAN = fixture('kernel.plan')
const DONE: Operation = {
  id: 'op-compute',
  kind: 'kernel.compute',
  actor: { kind: 'session', id: 's1', subject: null },
  state: 'done',
  progress: 1,
  message: null,
  result: JSON.stringify({ seq: 1, day_id: 'demo', plan_id: 'p-0103', version: 1, result: {} }),
}
const FAILED: Operation = {
  ...DONE,
  state: 'failed',
  progress: null,
  message: { key: 'kernel.compute.busy', params: { limit: 2 } },
  result: null,
}

function transport(overrides: Partial<Transport> = {}): Transport {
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
    command: async (call) => ({
      seq: 1,
      day_id: call.day_id ?? 'demo',
      plan_id: call.plan_id ?? null,
      version: 3,
      result: {},
    }) as Committed,
    startOperation: async () => DONE,
    ...overrides,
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

beforeEach(() => {
  window.history.replaceState(null, '', '/?day=demo&plan=p-0102')
})

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
  vi.restoreAllMocks()
})

describe('kernel factors form', () => {
  it('fills the fields from duration-variable.factors and labels their source', async () => {
    const store = createDataStore(transport())
    mount(
      <DataContext.Provider value={store}>
        <KernelFactors planId="p-0102" orderId="V-001" />
      </DataContext.Provider>,
    )
    await flush()

    const floor = host!.querySelector<HTMLInputElement>('input[aria-label="Этаж"]')!
    expect(floor.value).toBe('5')
    expect(host!.querySelector<HTMLInputElement>('input[aria-label="Подъездов"]')!.value).toBe('2')
    expect(host!.textContent).toContain('Характеристики дома')
    expect(host!.textContent).toContain('вручную')
  })

  it('sends set-factors and starts a kernel draft after saving', async () => {
    const base = transport()
    const command = vi.spyOn(base, 'command')
    const start = vi.spyOn(base, 'startOperation')
    const store = createDataStore(base)
    mount(
      <DataContext.Provider value={store}>
        <KernelFactors planId="p-0102" orderId="V-001" />
      </DataContext.Provider>,
    )
    await flush()

    change(host!.querySelector<HTMLInputElement>('input[aria-label="Этаж"]')!, '7')
    await act(async () => {
      host!.querySelector<HTMLButtonElement>('button[type=submit]')!.click()
      await new Promise((resolve) => setTimeout(resolve, 0))
    })
    await flush()

    expect(command).toHaveBeenCalledTimes(1)
    expect(command.mock.calls[0][0]).toMatchObject({
      name: 'duration-variable.set-factors',
      plan_id: 'p-0102',
      expected_version: 2,
      args: { order_id: 'V-001', factors: { floor: 7 } },
    })
    expect(start).toHaveBeenCalledTimes(1)
    expect(start.mock.calls[0][0]).toBe('kernel.compute')
    expect(start.mock.calls[0][1]).toMatchObject({
      day_id: 'demo',
      plan_id: 'p-0102',
      expected_version: 3,
      args: { plugins: MID_PLAN.plan!.params.plugins, settings: MID_PLAN.plan!.params.settings },
    })
  })

  it('shows the failure instead of the pending text when the recomputation fails', async () => {
    const base = transport({ startOperation: async () => FAILED })
    const store = createDataStore(base)
    mount(
      <DataContext.Provider value={store}>
        <KernelFactors planId="p-0102" orderId="V-001" />
      </DataContext.Provider>,
    )
    await flush()

    change(host!.querySelector<HTMLInputElement>('input[aria-label="Этаж"]')!, '7')
    await act(async () => {
      host!.querySelector<HTMLButtonElement>('button[type=submit]')!.click()
      await new Promise((resolve) => setTimeout(resolve, 0))
    })
    await flush()

    expect(host!.textContent).not.toContain('Сохранено, план пересчитывается')
    expect(host!.textContent).toContain('Сервис планирования не выполнил запрос')
  })
})
