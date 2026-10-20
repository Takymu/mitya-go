// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'

import type { PathsView, PlanView } from '../kernel/types'
import { fixture, fixtureTransport } from './fixture-transport'
import { usePathBatches } from './path-batches'
import { createDataStore, type Loaded, type Transport } from './store'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

it('stops an abandoned batch loop and releases its session', async () => {
  const pending: Array<(answer: PathsView) => void> = []
  const base = fixtureTransport()
  const query = vi.fn((name: string, args: Record<string, unknown>) => name === 'kernel.paths'
    ? new Promise<PathsView>((resolve) => pending.push(resolve))
    : base.query(name, args))
  const store = createDataStore({ ...base, query: query as Transport['query'] })
  const view: Loaded<PlanView> = { state: 'ready', data: fixture('kernel.plan'), error: null }
  const host = document.createElement('div')
  const root = createRoot(host)

  function Consumer() {
    usePathBatches(store, 'demo', view)
    return null
  }

  act(() => root.render(<Consumer />))
  expect(pending).toHaveLength(1)
  act(() => root.unmount())
  await act(async () => pending[0](fixture('kernel.paths')))
  expect(pending).toHaveLength(1)

  const nextRoot = createRoot(host)
  await act(async () => nextRoot.render(<Consumer />))
  expect(pending).toHaveLength(2)
  act(() => nextRoot.unmount())
})
