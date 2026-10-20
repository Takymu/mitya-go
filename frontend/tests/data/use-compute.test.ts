import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { KernelError } from '../../src/kernel/client'
import type { Operation } from '../../src/kernel/types'
import { fixtureTransport } from '../../src/data/fixture-transport'
import { usePlanTree } from '../../src/data/hooks'
import { createDataStore, type Transport } from '../../src/data/store'
import { COMPUTE, POLL_MS, useCompute } from '../../src/data/useCompute'
import { render } from './render'

const PARAMS = { day_id: 'demo', plan_id: 'p-0102', args: { settings: { kernel: { seed: 7 } } } }
const INVALID = { key: 'kernel.request.invalid', params: { fields: ['args.plugin'] } }

function operation(state: Operation['state'], progress: number | null, extra: Partial<Operation> = {}): Operation {
  const actor = { kind: 'session', id: 's1', subject: null }
  return { id: 'op-1', kind: COMPUTE, actor, state, progress, message: null, result: null, ...extra }
}

function computing(overrides: Partial<Transport>) {
  const transport = fixtureTransport(overrides)
  const spies = {
    start: vi.spyOn(transport, 'startOperation'),
    cancel: vi.spyOn(transport, 'cancelOperation'),
    query: vi.spyOn(transport, 'query'),
  }
  return { store: createDataStore(transport), ...spies }
}

beforeEach(() => {
  vi.useFakeTimers()
})

afterEach(() => {
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('useCompute', () => {
  it('publishes running variants and clears previews when the group commits', async () => {
    const variants = { variant_total: 3, variant_index: 2, variant_label: 'Меньший пробег', previews: [] }
    const { store } = computing({
      startOperation: async () => operation('running', 0.6, { result: JSON.stringify(variants) }),
      operation: async () => operation('done', 1, { result: JSON.stringify({ plan_id: 'p-0103' }) }),
    })
    await render(store, () => useCompute(PARAMS)).start()
    expect(render(store, () => useCompute(PARAMS))).toMatchObject({ variants, planId: null })
    await vi.advanceTimersByTimeAsync(POLL_MS)
    expect(render(store, () => useCompute(PARAMS))).toMatchObject({ variants: null, planId: 'p-0103' })
  })

  it('follows the calculation to the new plan and refreshes the tree', async () => {
    const committed = { seq: 12, day_id: 'demo', plan_id: 'p-0103', version: 1, result: {} }
    const polls = [operation('running', 0.4), operation('done', 1, { result: JSON.stringify(committed) })]
    const { store, start, query } = computing({
      startOperation: async () => operation('running', null),
      operation: async () => polls.shift() ?? operation('done', 1),
    })
    render(store, usePlanTree)
    await vi.advanceTimersByTimeAsync(0)

    await render(store, () => useCompute(PARAMS)).start()
    const started = render(store, () => useCompute(PARAMS))
    await vi.advanceTimersByTimeAsync(POLL_MS)
    const halfway = render(store, () => useCompute(PARAMS))
    await vi.advanceTimersByTimeAsync(POLL_MS)
    render(store, usePlanTree)

    expect(start.mock.calls).toEqual([[COMPUTE, PARAMS, expect.stringMatching(/^[0-9a-f]{32}$/)]])
    expect(started).toMatchObject({ state: 'running', progress: null, planId: null })
    expect(halfway).toMatchObject({ state: 'running', progress: 0.4 })
    expect(render(store, () => useCompute(PARAMS))).toMatchObject({ state: 'done', progress: 1, planId: 'p-0103' })
    expect(query.mock.calls.map(([name]) => name)).toEqual(['kernel.tree', 'kernel.tree'])
  })

  it('does not start the same calculation twice while it runs', async () => {
    const { store, start } = computing({
      startOperation: async () => operation('running', null),
      operation: async () => operation('running', 0.1),
    })

    await render(store, () => useCompute(PARAMS)).start()
    await render(store, () => useCompute(PARAMS)).start()

    expect(start).toHaveBeenCalledTimes(1)
  })

  it('cancels the running operation and shows it cancelled', async () => {
    let cancelled = false
    const { store, cancel } = computing({
      startOperation: async () => operation('running', 0.2),
      operation: async () => operation(cancelled ? 'cancelled' : 'running', 0.2),
      cancelOperation: async () => {
        cancelled = true
        return operation('running', 0.2)
      },
    })

    await render(store, () => useCompute(PARAMS)).start()
    await render(store, () => useCompute(PARAMS)).cancel()
    await vi.advanceTimersByTimeAsync(POLL_MS)

    expect(cancel.mock.calls).toEqual([['op-1', undefined]])
    expect(render(store, () => useCompute(PARAMS))).toMatchObject({ state: 'cancelled', planId: null })
  })

  it.each([undefined, 2])('remembers cancellation before the start response for variant %s', async (variant) => {
    let resolve!: (operation: Operation) => void
    const { store, cancel } = computing({
      startOperation: () => new Promise((done) => { resolve = done }),
      operation: async () => operation('cancelled', 0),
    })
    const compute = render(store, () => useCompute(PARAMS))
    const started = compute.start()
    await compute.cancel(variant)
    expect(cancel).not.toHaveBeenCalled()

    resolve(operation('running', 0))
    await started

    expect(cancel.mock.calls).toEqual([['op-1', variant]])
  })

  it('cancels one variant and retains completed previews after a batch cancellation', async () => {
    const variants = {
      variant_total: 2, variant_index: 2, variant_label: 'Меньший пробег', previews: [],
      variants: [{ index: 1, name: 'Меньше инженеров', state: 'done', progress: 1, remaining_s: 0 }],
    }
    const { store, cancel } = computing({
      startOperation: async () => operation('running', 0.6, { result: JSON.stringify(variants) }),
      operation: async () => operation('cancelled', 0.6, { result: JSON.stringify(variants) }),
    })
    await render(store, () => useCompute(PARAMS)).start()
    await render(store, () => useCompute(PARAMS)).cancel(2)
    expect(cancel.mock.calls).toEqual([['op-1', 2]])
    await vi.advanceTimersByTimeAsync(POLL_MS)
    expect(render(store, () => useCompute(PARAMS))).toMatchObject({ state: 'cancelled', variants })
  })

  it('gives the reason when the kernel refuses to start', async () => {
    const { store } = computing({
      startOperation: () => Promise.reject(new KernelError(422, { reasons: [INVALID] })),
    })

    await render(store, () => useCompute(PARAMS)).start()

    expect(render(store, () => useCompute(PARAMS))).toMatchObject({ state: 'failed', message: INVALID })
  })

  it('starts again with the same request id after a start lost on the network', async () => {
    const { store, start } = computing({ operation: async () => operation('running', 0.1) })
    start.mockRejectedValueOnce(new KernelError(0))

    await render(store, () => useCompute(PARAMS)).start()
    const lost = render(store, () => useCompute(PARAMS))
    await render(store, () => useCompute(PARAMS)).start()

    expect(lost).toMatchObject({ state: 'failed', message: { key: 'ui.data.unreachable', params: {} } })
    expect(start).toHaveBeenCalledTimes(2)
    expect(start.mock.calls[1][2]).toBe(start.mock.calls[0][2])
    expect(start.mock.calls[0][2]).toMatch(/^[0-9a-f]{32}$/)
  })

  it('gives the message of a calculation that failed on the server', async () => {
    const failed = { key: 'kernel.operation.failed', params: { kind: COMPUTE } }
    const { store } = computing({
      startOperation: async () => operation('running', null),
      operation: async () => operation('failed', null, { message: failed }),
    })

    await render(store, () => useCompute(PARAMS)).start()
    await vi.advanceTimersByTimeAsync(POLL_MS)

    expect(render(store, () => useCompute(PARAMS))).toMatchObject({ state: 'failed', message: failed, planId: null })
  })

  it('keeps following through a lost poll', async () => {
    const polls = [Promise.reject(new KernelError(0)), Promise.resolve(operation('running', 0.6))]
    polls[0].catch(() => undefined)
    const { store } = computing({
      startOperation: async () => operation('running', null),
      operation: () => polls.shift() ?? Promise.resolve(operation('running', 0.6)),
    })

    await render(store, () => useCompute(PARAMS)).start()
    await vi.advanceTimersByTimeAsync(POLL_MS)
    await vi.advanceTimersByTimeAsync(POLL_MS)

    expect(render(store, () => useCompute(PARAMS))).toMatchObject({ state: 'running', progress: 0.6 })
  })
})
