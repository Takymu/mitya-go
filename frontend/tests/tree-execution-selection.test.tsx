// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import App from '../src/App'
import { api } from '../src/api'
import { useEditor } from '../src/shell/editor-context'
import { DataContext } from '../src/data/hooks'
import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { forgetCompute } from '../src/data/last-compute'
import { createDataStore, type DataStore } from '../src/data/store'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

vi.mock('../src/shell/EditorShell', () => ({
  EditorShell: () => {
    const { actions } = useEditor()
    return <>
      <button onClick={() => actions.selectForExecution('kernel-target')}>kernel</button>
      <button onClick={() => actions.selectForExecution('legacy-target')}>legacy</button>
    </>
  },
}))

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

describe('tree execution selection', () => {
  it('selects the target kernel plan in its owning day without the legacy endpoint', async () => {
    const tree = fixture('kernel.tree')
    const targetDay = structuredClone(tree.folders[0].days[0])
    targetDay.day.id = 'target-day'
    targetDay.plans[0].plan = { ...targetDay.plans[0].plan, id: 'kernel-target', day_id: 'target-day', version: 1 }
    targetDay.plans = [targetDay.plans[0]]
    tree.folders[0].days.push(targetDay)
    const current = fixture('kernel.plan')
    current.day.id = 'target-day'
    current.plan = { ...current.plan!, id: 'kernel-target', day_id: 'target-day', version: 7 }
    const base = fixtureTransport()
    const transport = fixtureTransport({
      query: async (name, args) => {
        if (name === 'kernel.tree') {
          return tree as never
        }
        if (name === 'kernel.plan' && args.day_id === 'target-day') {
          return current as never
        }
        return base.query(name, args)
      },
    }, { days: ['target-day'], plans: ['kernel-target'] })
    const command = vi.spyOn(transport, 'command')
    const legacy = vi.spyOn(api, 'select').mockRejectedValue(new Error('legacy selection'))
    const store = createDataStore(transport)
    const invalidate = vi.spyOn(store, 'invalidate')
    await mount(store)

    await act(async () => { find<HTMLButtonElement>('button').click() })
    await tick(2)
    const confirm = document.querySelector<HTMLButtonElement>('.switch-confirm .primary')
    if (confirm !== null) {
      await act(async () => { confirm.click() })
    }
    await tick(2)

    expect(command).toHaveBeenCalledWith({ name: 'kernel.select', day_id: 'target-day', plan_id: 'kernel-target', expected_version: 7 })
    expect(legacy).not.toHaveBeenCalled()
    expect(invalidate).toHaveBeenCalled()
  })

  it('keeps legacy selection for plans outside the kernel tree', async () => {
    const transport = fixtureTransport()
    const command = vi.spyOn(transport, 'command')
    const legacy = vi.spyOn(api, 'select').mockRejectedValue(new Error('legacy selection'))
    await mount(createDataStore(transport))

    await act(async () => { find<HTMLButtonElement>('button:nth-of-type(2)').click() })
    await tick(2)

    const confirm = document.querySelector<HTMLButtonElement>('.switch-confirm .primary')
    if (confirm !== null) {
      await act(async () => { confirm.click() })
    }
    await tick(2)

    expect(legacy).toHaveBeenCalledWith('legacy-target')
    expect(command).not.toHaveBeenCalled()
  })
})
