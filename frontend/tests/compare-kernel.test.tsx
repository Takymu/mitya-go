// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { api } from '../src/api'
import { DataContext } from '../src/data/hooks'
import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { createDataStore, type DataStore, type Transport } from '../src/data/store'
import type { PlanView } from '../src/kernel/types'
import { useComparedPlans } from '../src/useComparedPlans'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
let host: HTMLElement | null = null

function Probe({ dayId, kernelDay, targetId }: { dayId: string; kernelDay: boolean; targetId: string }) {
  const compared = useComparedPlans({ tab: 'compare', targetId, dayId, kernelDay, plan: null, onError: () => undefined })
  const matched = compared.byId[targetId]
  if (matched === undefined) {
    return <span>loading</span>
  }
  return (
    <span>
      {matched.optimized.id} {matched.scenario.id} {matched.optimized.metrics.assigned} {matched.baseline?.id ?? 'none'}
    </span>
  )
}

async function flush() {
  for (let index = 0; index < 3; index += 1) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0))
    })
  }
}

function planViewFor(planId: string, version: number, assigned: number): PlanView {
  const view = fixture('kernel.plan')
  view.plan = planId === 'p-0101'
    ? { ...view.plan!, id: planId, version, parent_id: null, name: 'План дня' }
    : { ...view.plan!, id: planId, version, parent_id: 'p-0101' }
  view.metrics = view.metrics.map((metric) => (metric.key === 'kernel.placed' ? { ...metric, value: assigned } : metric))
  return view
}

async function mount(store: DataStore, props: { dayId: string; kernelDay: boolean; targetId: string }) {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => {
    root!.render(
      <DataContext.Provider value={store}>
        <Probe {...props} />
      </DataContext.Provider>,
    )
  })
  for (let index = 0; index < 3; index += 1) {
    await act(async () => {
      await new Promise((resolve) => setTimeout(resolve, 0))
    })
  }
  return host
}

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
})

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('kernel plan comparison', () => {
  it('loads a kernel plan through kernel.plan and kernel.paths instead of the legacy plan api', async () => {
    const base = fixtureTransport()
    const transport: Partial<Transport> = {
      query: async (name, args) => {
        if (name === 'kernel.plan') {
          return ((args as { plan_id?: string }).plan_id === 'p-0101' ? planViewFor('p-0101', 1, 9) : planViewFor('p-0102', 2, 10)) as never
        }
        return base.query(name)
      },
    }
    const query = vi.spyOn(transport, 'query')
    const legacy = vi.spyOn(api, 'getPlan')
    const box = await mount(createDataStore(transport), { dayId: 'demo', kernelDay: true, targetId: 'p-0102' })

    expect(box.textContent).toBe('p-0102 demo 10 p-0101')
    expect(query.mock.calls.map(([name]) => name)).toEqual(expect.arrayContaining(['kernel.plan', 'kernel.paths']))
    expect(legacy).not.toHaveBeenCalled()
  })

  it('loads the parent plan as the real baseline', async () => {
    const base = fixtureTransport()
    const transport: Partial<Transport> = {
      query: async (name, args) => {
        if (name !== 'kernel.plan') {
          return base.query(name)
        }
        return ((args as { plan_id?: string }).plan_id === 'p-0101' ? planViewFor('p-0101', 1, 9) : planViewFor('p-0102', 2, 10)) as never
      },
    }

    const box = await mount(createDataStore(transport), { dayId: 'demo', kernelDay: true, targetId: 'p-0102' })

    expect(box.textContent).toBe('p-0102 demo 10 p-0101')
  })

  it('has no baseline for the day base plan instead of comparing it with itself', async () => {
    const base = fixtureTransport()
    const transport: Partial<Transport> = {
      query: async (name, args) => {
        if (name !== 'kernel.plan') {
          return base.query(name)
        }
        return ((args as { plan_id?: string }).plan_id === 'p-0102' ? planViewFor('p-0102', 2, 10) : planViewFor('p-0101', 1, 9)) as never
      },
    }

    const box = await mount(createDataStore(transport), { dayId: 'demo', kernelDay: true, targetId: 'p-0101' })

    expect(box.textContent).toBe('p-0101 demo 9 none')
  })

  it('reloads a cached kernel plan after the shared store is invalidated by an undo', async () => {
    let version = 2
    let assigned = 10
    const base = fixtureTransport()
    const query = vi.fn(async (name: string, args?: object) => {
      if (name !== 'kernel.plan') {
        return base.query(name)
      }
      return ((args as { plan_id?: string } | undefined)?.plan_id === 'p-0101' ? planViewFor('p-0101', 1, 9) : planViewFor('p-0102', version, assigned)) as never
    })
    const transport: Partial<Transport> = { query }
    const store = createDataStore(transport)
    const box = await mount(store, { dayId: 'demo', kernelDay: true, targetId: 'p-0102' })

    expect(box.textContent).toBe('p-0102 demo 10 p-0101')

    version = 3
    assigned = 11
    await act(async () => {
      store.invalidate()
    })
    await flush()

    expect(box.textContent).toBe('p-0102 demo 11 p-0101')
    expect(query.mock.calls.filter(([name]) => name === 'kernel.plan')).toHaveLength(4)
  })
})
