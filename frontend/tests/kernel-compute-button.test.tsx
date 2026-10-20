// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import App from '../src/App'
import { DEFAULT_PARAMS } from '../src/components/PlanControl'
import { DataContext } from '../src/data/hooks'
import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { forgetCompute } from '../src/data/last-compute'
import { createDataStore, type DataStore } from '../src/data/store'
import { KernelError } from '../src/kernel/client'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

vi.mock('../src/components/MapView', () => ({ MapView: () => null }))

let root: Root | null = null
let host: HTMLElement | null = null

function json(body: unknown, status = 200): Response {
  return { ok: status < 400, status, json: async () => body } as Response
}

async function tick(times = 1) {
  for (let index = 0; index < times; index += 1) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0))
    })
  }
}

async function mount(store: DataStore) {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => {
    root!.render(
      <DataContext.Provider value={store}>
        <App />
      </DataContext.Provider>,
    )
  })
  await tick(6)
  return host
}

function find<T extends Element>(selector: string): T {
  const found = document.querySelector<T>(selector)
  if (found === null) {
    throw new Error(`no element ${selector}`)
  }
  return found
}

beforeEach(() => {
  forgetCompute()
  localStorage.clear()
  window.history.replaceState(null, '', '/?day=demo&plan=p-0102')
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }))
  vi.stubGlobal(
    'fetch',
    vi.fn(async (input: RequestInfo | URL) => {
      const url = String(input)
      if (url === '/api/scenarios' || url.startsWith('/api/saved')) {
        return json([])
      }
      if (url.startsWith('/api/plans/current')) {
        return json(null)
      }
      return json({}, 404)
    }),
  )
})

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('planning button on a kernel day', () => {
  it('starts a kernel compute operation from the App action with the day and the chosen limit', async () => {
    const transport = fixtureTransport()
    const start = vi.spyOn(transport, 'startOperation')
    const store = createDataStore(transport)
    await mount(store)

    await act(async () => {
      find<HTMLButtonElement>('.tr-project.is-current .tr-day-create').click()
    })
    await tick(4)

    expect(start).toHaveBeenCalledTimes(1)
    const [name, call] = start.mock.calls[0]
    expect(name).toBe('kernel.compute')
    expect(call).toMatchObject({ day_id: 'demo' })
    expect(call.args).toMatchObject({ settings: { kernel: { time_limit_s: DEFAULT_PARAMS.timeLimit } } })
  })

  it('persists a pinned order through the kernel before App starts the compute', async () => {
    const transport = fixtureTransport()
    const command = vi.spyOn(transport, 'command')
    const start = vi.spyOn(transport, 'startOperation')
    const store = createDataStore(transport)
    await mount(store)

    const toggle = find<HTMLElement>('.req-toggle')
    const order = toggle.closest('tr')?.querySelector('.ls-id b')?.textContent ?? ''
    await act(async () => {
      toggle.click()
    })
    await tick(2)

    expect(command).toHaveBeenCalledTimes(1)
    expect(command.mock.calls[0][0]).toMatchObject({ name: 'manual-edit.pin', day_id: 'demo', args: { order_id: order } })

    await act(async () => {
      find<HTMLButtonElement>('.tr-project.is-current .tr-day-create').click()
    })
    await tick(4)

    expect(start).toHaveBeenCalledTimes(1)
    const [, call] = start.mock.calls[0]
    expect(call.args).toMatchObject({ plugins: expect.arrayContaining(['manual-edit']) })
    expect(command.mock.calls[0][0].name).toBe('manual-edit.pin')
  })

  it('uses the kernel day id when the selected day is a kernel day', async () => {
    const tree = fixture('kernel.tree')
    tree.folders[0].days[0].day.id = 'day-1'
    const plan = fixture('kernel.plan')
    plan.day.id = 'day-1'
    const base = fixtureTransport({}, { days: ['day-1'] })
    const transport = fixtureTransport(
      {
        query: async (name, args) => {
          if (name === 'kernel.tree') {
            return tree as never
          }
          if (name === 'kernel.plan' && (args as { day_id?: string }).day_id === 'day-1') {
            return plan as never
          }
          return base.query(name, args)
        },
      },
      { days: ['day-1'] },
    )
    const start = vi.spyOn(transport, 'startOperation')
    const command = vi.spyOn(transport, 'command')
    window.history.replaceState(null, '', '/?day=day-1&plan=p-0102')
    const store = createDataStore(transport)
    await mount(store)

    const toggle = find<HTMLElement>('.req-toggle')
    const order = toggle.closest('tr')?.querySelector('.ls-id b')?.textContent ?? ''
    await act(async () => {
      toggle.click()
    })
    await tick(2)
    expect(command.mock.calls[0][0]).toMatchObject({ name: 'manual-edit.pin', day_id: 'day-1', args: { order_id: order } })

    await act(async () => {
      find<HTMLButtonElement>('.tr-project.is-current .tr-day-create').click()
    })
    await tick(4)
    expect(start.mock.calls[0][1]).toMatchObject({ day_id: 'day-1' })
  })

  it('rolls a failed pin back and does not start the compute until the pin is persisted', async () => {
    const transport = fixtureTransport({ command: () => Promise.reject(new KernelError(500)) })
    const start = vi.spyOn(transport, 'startOperation')
    const command = vi.spyOn(transport, 'command')
    const store = createDataStore(transport)
    await mount(store)

    const toggle = find<HTMLElement>('.req-toggle')
    const before = toggle.getAttribute('aria-pressed')
    await act(async () => {
      toggle.click()
    })
    await tick(4)

    expect(command).toHaveBeenCalledTimes(1)
    expect(toggle.getAttribute('aria-pressed')).toBe(before)
    expect(document.querySelector('[role="alert"]')?.textContent).toContain('Сервис планирования не выполнил запрос')

    await act(async () => {
      find<HTMLButtonElement>('.tr-project.is-current .tr-day-create').click()
    })
    await tick(4)

    expect(start).not.toHaveBeenCalled()
  })
})
