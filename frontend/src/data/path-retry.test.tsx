// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'

import type { PathsView, PlanView } from '../kernel/types'
import { fixture, fixtureTransport } from './fixture-transport'
import { usePathBatches } from './path-batches'
import { createDataStore, type Loaded, type Transport } from './store'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

it('asks again for routes that came back as estimated lines', async () => {
  vi.useFakeTimers()
  const base = fixtureTransport()
  const paths = fixture('kernel.paths')
  const estimated = { ...paths, estimated: Object.fromEntries(Object.entries(paths.estimated).map(([id, legs]) => [id, legs.map(() => true)])) }
  let calls = 0
  const query = vi.fn(async (name: string, args: Record<string, unknown>) => {
    if (name !== 'kernel.paths') return base.query(name, args)
    calls += 1
    return calls <= 6 ? estimated : paths
  })
  const store = createDataStore({ ...base, query: query as Transport['query'] })
  const view: Loaded<PlanView> = { state: 'ready', data: fixture('kernel.plan'), error: null }
  const seen: Loaded<PathsView>[] = []
  function Consumer() {
    seen.push(usePathBatches(store, 'demo', view))
    return null
  }
  const root = createRoot(document.createElement('div'))
  try {
    act(() => root.render(<Consumer />))
    await act(async () => { await vi.advanceTimersByTimeAsync(10) })
    const first = calls
    expect(Object.values(seen.at(-1)!.data!.estimated).flat().some(Boolean)).toBe(true)
    await act(async () => { await vi.advanceTimersByTimeAsync(36_000) })
    expect(calls).toBeGreaterThan(first)
  } finally {
    act(() => root.unmount())
    vi.useRealTimers()
  }
})
