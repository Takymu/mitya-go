// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'

import type { PathsView, PlanView } from '../kernel/types'
import { fixture, fixtureTransport } from './fixture-transport'
import { usePathBatches } from './path-batches'
import { createDataStore, type Loaded, type Transport } from './store'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

it('keeps the routes of a plan when it is opened again or the day data changes', async () => {
  const pending: Array<(answer: PathsView) => void> = []
  const base = fixtureTransport()
  const query = vi.fn((name: string, args: Record<string, unknown>) => name === 'kernel.paths'
    ? new Promise<PathsView>((resolve) => pending.push(resolve))
    : base.query(name, args))
  const store = createDataStore({ ...base, query: query as Transport['query'] })
  const view: Loaded<PlanView> = { state: 'ready', data: fixture('kernel.plan'), error: null }
  const host = document.createElement('div')
  const root = createRoot(host)
  const seen: Loaded<PathsView>[] = []

  function Consumer() {
    seen.push(usePathBatches(store, 'demo', view))
    return null
  }

  act(() => root.render(<Consumer />))
  await act(() => new Promise((resolve) => setTimeout(resolve, 0)))
  act(() => store.invalidate())
  for (let round = 0; round < 5; round += 1) {
    await act(async () => {
      pending.forEach((resolve) => resolve(fixture('kernel.paths')))
      await new Promise((resolve) => setTimeout(resolve, 0))
    })
  }
  act(() => root.unmount())
  const requested = pending.length

  const nextRoot = createRoot(host)
  act(() => nextRoot.render(<Consumer />))
  await act(() => new Promise((resolve) => setTimeout(resolve, 0)))
  expect(pending).toHaveLength(requested)
  expect(seen.at(-1)?.data?.legs).not.toEqual({})
  act(() => nextRoot.unmount())
})
