import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { KernelError } from '../../src/kernel/client'
import type { KernelQueries } from '../../src/kernel/types'
import { fixture, fixtureTransport } from '../../src/data/fixture-transport'
import { useCard, useCompare, useDayView, usePaths, usePlanTree, usePlanView, useSettingsView } from '../../src/data/hooks'
import { createDataStore, queryKey, type Loaded } from '../../src/data/store'
import { atUrl, render, settle } from './render'

const PLAN_MISSING = { key: 'kernel.plan.missing', params: { plan: 'p-0102' } }

const HOOKS: [string, () => Loaded<unknown>, keyof KernelQueries, Record<string, unknown>][] = [
  ['usePlanView', () => usePlanView('p-0102'), 'kernel.plan', { day_id: 'demo', plan_id: 'p-0102' }],
  ['useDayView', () => useDayView('demo', 51600), 'kernel.day', { day_id: 'demo', at_s: 51600 }],
  ['usePlanTree', () => usePlanTree(), 'kernel.tree', {}],
  ['useCompare', () => useCompare('p-0101', 'p-0102'), 'kernel.compare', { a: 'p-0101', b: 'p-0102' }],
  ['usePaths', () => usePaths('p-0102'), 'kernel.paths', { day_id: 'demo', plan_id: 'p-0102' }],
  [
    'useCard',
    () => useCard({ order_id: 'V-1' }),
    'kernel.card',
    { day_id: 'demo', plan_id: 'p-0102', order_id: 'V-1', engineer_id: null },
  ],
  ['useSettingsView', () => useSettingsView(), 'kernel.settings', {}],
]

function failing(error: KernelError) {
  return createDataStore(fixtureTransport({ query: () => Promise.reject(error) }))
}

beforeEach(() => {
  atUrl('?day=demo&plan=p-0102')
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe.each(HOOKS)('%s', (_, hook, name, args) => {
  it('is loading, then ready with the kernel answer', async () => {
    const transport = fixtureTransport()
    const query = vi.spyOn(transport, 'query')
    const store = createDataStore(transport)

    expect(render(store, hook)).toEqual({ state: 'loading', data: null, error: null })
    await settle()

    expect(render(store, hook)).toEqual({ state: 'ready', data: fixture(name), error: null })
    expect(query.mock.calls).toEqual([[name, args]])
  })

  it('gives the kernel reason as the error', async () => {
    const store = failing(new KernelError(404, { reasons: [PLAN_MISSING] }))

    render(store, hook)
    await settle()

    expect(render(store, hook)).toEqual({ state: 'error', data: null, error: PLAN_MISSING })
  })

  it('is off when the service has no kernel', async () => {
    const store = failing(new KernelError(404))

    render(store, hook)
    await settle()

    expect(render(store, hook)).toEqual({ state: 'off', data: null, error: null })
  })

  it('says the service does not answer when the network fails', async () => {
    const store = failing(new KernelError(0))

    render(store, hook)
    await settle()

    expect(render(store, hook).error).toEqual({ key: 'ui.data.unreachable', params: {} })
  })
})

describe('shared cache', () => {
  it('asks the kernel once for the same query from two screens', async () => {
    const transport = fixtureTransport()
    const query = vi.spyOn(transport, 'query')
    const store = createDataStore(transport)

    render(store, () => usePlanView('p-0102'))
    render(store, () => usePlanView('p-0102'))
    await settle()

    expect(render(store, () => usePlanView('p-0102')).state).toBe('ready')
    expect(query).toHaveBeenCalledTimes(1)
  })

  it('asks again at once for a screen on view when the data goes stale', async () => {
    const transport = fixtureTransport()
    const query = vi.spyOn(transport, 'query')
    const store = createDataStore(transport)
    render(store, usePlanTree)
    await settle()
    const onView = vi.fn()
    store.subscribe(queryKey('kernel.tree', {}), onView)

    store.invalidate()
    await settle()

    expect(query).toHaveBeenCalledTimes(2)
    expect(onView).toHaveBeenCalledTimes(1)
  })

  it('asks again after an error when a screen opens it anew', async () => {
    const transport = fixtureTransport()
    const query = vi.spyOn(transport, 'query').mockRejectedValueOnce(new KernelError(0))
    const store = createDataStore(transport)
    render(store, usePlanTree)
    await settle()

    const close = store.subscribe(queryKey('kernel.tree', {}), () => undefined)
    await settle()
    close()

    expect(query).toHaveBeenCalledTimes(2)
    expect(render(store, usePlanTree)).toEqual({ state: 'ready', data: fixture('kernel.tree'), error: null })
  })

  it('keeps the newest answer when an older one arrives late', async () => {
    const answers: ((view: unknown) => void)[] = []
    const transport = fixtureTransport({ query: <T>() => new Promise<T>((resolve) => answers.push(resolve as never)) })
    const store = createDataStore(transport)
    render(store, usePlanTree)
    store.invalidate()
    render(store, usePlanTree)

    answers[1]({ folders: [] })
    await settle()
    answers[0](fixture('kernel.tree'))
    await settle()

    expect(render(store, usePlanTree).data).toEqual({ folders: [] })
  })

  it('does not ask without a project in the link', () => {
    atUrl('?plan=p-0102')
    const transport = fixtureTransport()
    const query = vi.spyOn(transport, 'query')

    const answer = render(createDataStore(transport), () => usePlanView('p-0102'))

    expect(answer).toEqual({ state: 'error', data: null, error: { key: 'ui.data.no-day', params: {} } })
    expect(query).not.toHaveBeenCalled()
  })

  it('does not ask for a comparison without both plans', () => {
    const transport = fixtureTransport()
    const query = vi.spyOn(transport, 'query')

    const answer = render(createDataStore(transport), () => useCompare('p-0101', null))

    expect(answer.error).toEqual({ key: 'ui.data.no-plan', params: {} })
    expect(query).not.toHaveBeenCalled()
  })

  it('forgets old day moments beyond its size and asks for them again', async () => {
    const transport = fixtureTransport()
    const query = vi.spyOn(transport, 'query')
    const store = createDataStore(transport)

    for (let second = 0; second < 100; second += 1) {
      render(store, () => useDayView('demo', second))
    }
    await settle()
    render(store, () => useDayView('demo', 99))
    render(store, () => useDayView('demo', 0))

    expect(query).toHaveBeenCalledTimes(101)
  })
})
