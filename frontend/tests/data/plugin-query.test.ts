import { describe, expect, it, vi } from 'vitest'

import { fixtureTransport } from '../../src/data/fixture-transport'
import { usePluginQuery } from '../../src/data/hooks'
import { createDataStore, queryKey, type Loaded } from '../../src/data/store'
import { render, settle } from './render'

const ANSWER = { order_id: 'V-1', stars: 4 }
const ARGS = { day_id: 'demo', plan_id: 'p-0102', order_id: 'V-1' }
const NAME = 'execution-facts.completion' as const

function storeWithQuery(answer: unknown = ANSWER) {
  const transport = fixtureTransport({ query: async <T,>() => answer as T })
  const query = vi.spyOn(transport, 'query')
  return { store: createDataStore(transport), query }
}

describe('usePluginQuery', () => {
  it('reads a plugin answer through the shared store', async () => {
    const { store, query } = storeWithQuery()

    expect(render(store, () => usePluginQuery(NAME, ARGS))).toEqual({ state: 'loading', data: null, error: null })
    await settle()

    expect(render(store, () => usePluginQuery(NAME, ARGS))).toEqual({ state: 'ready', data: ANSWER, error: null })
    expect(query.mock.calls).toEqual([[NAME, ARGS]])
  })

  it('asks once for the same plugin query from two screens', async () => {
    const { store, query } = storeWithQuery()

    render(store, () => usePluginQuery(NAME, ARGS))
    render(store, () => usePluginQuery(NAME, ARGS))
    await settle()

    expect(query).toHaveBeenCalledTimes(1)
  })

  it('asks again for a screen on view after invalidation', async () => {
    const { store, query } = storeWithQuery()
    render(store, () => usePluginQuery(NAME, ARGS))
    await settle()
    const listener = vi.fn()
    store.subscribe(queryKey(NAME, ARGS), listener)

    store.invalidate()
    await settle()

    expect(query).toHaveBeenCalledTimes(2)
    expect(listener).toHaveBeenCalledTimes(1)
  })

  it('does not ask without arguments and says there is no plan', () => {
    const { store, query } = storeWithQuery()

    const answer = render(store, () => usePluginQuery(NAME, null)) as Loaded<unknown>

    expect(answer).toEqual({ state: 'error', data: null, error: { key: 'ui.data.no-plan', params: {} } })
    expect(query).not.toHaveBeenCalled()
  })
})
