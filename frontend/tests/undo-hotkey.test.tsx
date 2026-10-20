// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import App from '../src/App'
import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { DataContext } from '../src/data/hooks'
import { createDataStore, type DataStore, type Transport } from '../src/data/store'
import { I18nProvider } from '../src/i18n/I18nProvider'
import { KernelError } from '../src/kernel/client'
import type { PlanView } from '../src/kernel/types'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

vi.mock('../src/components/MapView', () => ({ MapView: () => null }))

interface Mounted {
  root: Root
  node: HTMLElement
  command: ReturnType<typeof vi.fn>
  store: DataStore
}

const mounted: Mounted[] = []

function json(body: unknown, status = 200): Response {
  return { ok: status < 400, status, json: async () => body } as Response
}

function planView(undo: PlanView['undo'] = fixture('kernel.plan').undo): PlanView {
  return { ...fixture('kernel.plan'), undo }
}

async function mountApp(store: DataStore): Promise<Mounted> {
  const command = vi.spyOn(store.transport, 'command')
  const node = document.createElement('div')
  document.body.appendChild(node)
  const root = createRoot(node)
  await act(async () => {
    root.render(
      <I18nProvider>
        <DataContext.Provider value={store}>
          <App />
        </DataContext.Provider>
      </I18nProvider>,
    )
  })
  await tick(6)
  const entry = { root, node, command, store }
  mounted.push(entry)
  return entry
}

function planQuery(undo: PlanView['undo']): Partial<Transport> {
  const base = fixtureTransport()
  return {
    query: async (name, args) => (name === 'kernel.plan' ? (planView(undo) as never) : base.query(name, args)),
  }
}

async function press(init: KeyboardEventInit) {
  await act(async () => {
    window.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init }))
    await new Promise((resolve) => setTimeout(resolve, 0))
  })
}

beforeEach(() => {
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
      if (url.startsWith('/api/plugins')) {
        return json([])
      }
      if (url.startsWith('/api/i18n/')) {
        return json({ 'manual-edit': { move: 'Отменить перенос', pin: 'Отменить закрепление' }, kernel: { 'undo.no-move': 'Отменить перенос нельзя: после него был новый расчёт' } })
      }
      if (url.startsWith('/api/plans/current')) {
        return json(null)
      }
      return json({}, 404)
    }),
  )
})

afterEach(async () => {
  for (const { root, node } of mounted.splice(0)) {
    await act(async () => root.unmount())
    node.remove()
  }
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('plan undo', () => {
  it('edits the kernel on ctrl z and cmd z with the plan version', async () => {
    const { command } = await mountApp(createDataStore(fixtureTransport()))

    await press({ code: 'KeyZ', key: 'я', ctrlKey: true })
    await press({ code: 'KeyZ', key: 'z', metaKey: true })

    expect(command).toHaveBeenCalledTimes(2)
    expect(command.mock.calls[0][0]).toMatchObject({ name: 'kernel.undo', day_id: 'demo', plan_id: 'p-0102', expected_version: 2 })
    expect(command.mock.calls[1][0]).toMatchObject({ name: 'kernel.undo' })
  })

  it('shows the action of the last move and disables the button without one', async () => {
    const move = { ...fixture('kernel.plan').undo!, action: 'manual-edit.move' }
    await mountApp(createDataStore(fixtureTransport(planQuery(move))))
    const button = document.querySelector<HTMLButtonElement>('.sh-undo-button')
    expect(button?.textContent).toContain('Отменить перенос')
    expect(button?.disabled).toBe(false)
    expect(button?.title).toMatch(/14:09/)

    const empty = await mountApp(createDataStore(fixtureTransport(planQuery(null))))
    const emptyButton = empty.node.querySelector<HTMLButtonElement>('.sh-undo-button')
    expect(emptyButton?.disabled).toBe(true)
  })

  it('shows the kernel reason when the move cannot be undone', async () => {
    const reason = { key: 'kernel.undo.no-move', params: {} }
    const transport = fixtureTransport({ command: () => Promise.reject(new KernelError(422, { reasons: [reason] })) })
    await mountApp(createDataStore(transport))

    await press({ code: 'KeyZ', key: 'я', ctrlKey: true })
    await tick(2)

    expect(document.querySelector('.sh-undo-reason')?.textContent).toContain('Отменить перенос нельзя')
  })

  it('disables the kernel undo instead of falling back to the legacy action while its view is unavailable', async () => {
    const transport: Partial<Transport> = {
      query: (name) => (name === 'kernel.tree' ? Promise.resolve(fixture('kernel.tree') as never) : Promise.reject(new KernelError(503))),
    }
    const { command } = await mountApp(createDataStore(fixtureTransport(transport)))
    const button = document.querySelector<HTMLButtonElement>('.sh-undo-button')

    expect(button?.disabled).toBe(true)
    await press({ code: 'KeyZ', key: 'я', ctrlKey: true })

    expect(command).not.toHaveBeenCalled()
  })

  it('opens and undoes through App, then shows the returned routes and KPIs with no undo left', async () => {
    let undone = false
    const base = fixtureTransport()
    const transport: Partial<Transport> = {
      query: async (name) => {
        if (name === 'kernel.plan') {
          return (undone ? changedView() : planView()) as never
        }
        if (name === 'kernel.paths') {
          const paths = fixture('kernel.paths')
          return (undone ? { ...paths, plan: { id: 'p-0102', version: 3 } } : paths) as never
        }
        if (name === 'kernel.tree') {
          return (undone ? changedTree() : fixture('kernel.tree')) as never
        }
        return base.query(name)
      },
      command: async (call) => {
        const committed = await base.command(call)
        if (call.name === 'kernel.undo') {
          undone = true
        }
        return committed
      },
    }
    const { command } = await mountApp(createDataStore(transport))

    const button = document.querySelector<HTMLButtonElement>('.sh-undo-button')!
    expect(button.disabled).toBe(false)
    expect(figuresOf('Авария 14:07')).toContain('10')
    expect(orderRow('V-009')?.textContent).toContain('Инженер 07')

    await press({ code: 'KeyZ', key: 'я', ctrlKey: true })
    await tick(8)

    expect(command.mock.calls[0][0]).toMatchObject({ name: 'kernel.undo', day_id: 'demo', plan_id: 'p-0102', expected_version: 2 })
    expect(document.querySelector<HTMLButtonElement>('.sh-undo-button')?.disabled).toBe(true)
    expect(figuresOf('Авария 14:07')).toContain('11')
    expect(orderRow('V-009')?.textContent).toContain('Инженер 10')
  })
})
function changedView(): PlanView {
  const view = structuredClone(fixture('kernel.plan'))
  const moved = view.routes.E07.visits.shift()!
  view.plan!.routes.E07 = view.plan!.routes.E07.filter((id) => id !== moved.order_id)
  view.plan!.routes.E10 = [...view.plan!.routes.E10, moved.order_id]
  view.routes.E10 = { ...view.routes.E10, visits: [...view.routes.E10.visits, moved] }
  view.plan!.version = 3
  view.undo = null
  view.metrics = view.metrics.map((metric) => {
    if (metric.key === 'kernel.distance') {
      return { ...metric, value: 58000 }
    }
    return metric
  })
  return view
}

function changedTree() {
  const tree = structuredClone(fixture('kernel.tree'))
  for (const folder of tree.folders) {
    for (const day of folder.days) {
      for (const row of day.plans) {
        if (row.plan.id === 'p-0102') {
          row.metrics = row.metrics.map((metric) => {
            if (metric.key === 'kernel.placed') {
              return { ...metric, value: 11 }
            }
            if (metric.key === 'kernel.distance') {
              return { ...metric, value: 58000 }
            }
            return metric
          })
        }
      }
    }
  }
  return tree
}

function figuresOf(name: string): string {
  const row = [...document.querySelectorAll('.tr-plan')].find((item) => item.textContent?.includes(name))
  return row?.querySelector('.tr-plan-figures')?.textContent ?? ''
}

function orderRow(id: string): Element | undefined {
  return [...document.querySelectorAll('.ls-row')].find((item) => item.textContent?.includes(id))
}

async function tick(times = 1) {
  for (let index = 0; index < times; index += 1) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0))
    })
  }
}
