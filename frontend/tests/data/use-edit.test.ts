import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { KernelError } from '../../src/kernel/client'
import type { PlanView } from '../../src/kernel/types'
import { fixture, fixtureTransport } from '../../src/data/fixture-transport'
import { usePlanTree, usePlanView } from '../../src/data/hooks'
import { createDataStore, type Transport } from '../../src/data/store'
import { useEdit } from '../../src/data/useEdit'
import { atUrl, render, settle } from './render'

const MOVE = { name: 'manual.move', args: { order_id: 'V-1', engineer_id: 'E02' } }
const CONFLICT = {
  plan_id: 'p-0102',
  expected: 2,
  actual: 3,
  reason: { key: 'kernel.conflict', params: { plan: 'p-0102', expected: 2, actual: 3 } },
}
const PAST = {
  message: { key: 'kernel.violation.past', params: { engineer_id: 'E02', order_id: 'V-1' } },
  order_id: 'V-1',
  engineer_id: 'E02',
}

function planAt(version: number): PlanView {
  const view = fixture('kernel.plan')
  return { ...view, plan: view.plan && { ...view.plan, version } }
}

function editing(overrides: Partial<Transport> = {}) {
  const transport = fixtureTransport(overrides)
  const command = vi.spyOn(transport, 'command')
  const query = vi.spyOn(transport, 'query')
  return { store: createDataStore(transport), command, query }
}

beforeEach(() => {
  atUrl('?day=demo&plan=p-0102')
})

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('useEdit', () => {
  it('sends the command against the plan version on screen', async () => {
    const { store, command } = editing()

    await render(store, useEdit).run(MOVE)

    expect(command).toHaveBeenCalledTimes(1)
    expect(command.mock.calls[0][0]).toEqual({ ...MOVE, day_id: 'demo', plan_id: 'p-0102', expected_version: 2 })
    expect(render(store, useEdit).state).toBe('idle')
  })

  it('refreshes every screen after a committed command and keeps the old answer meanwhile', async () => {
    let version = 2
    const { store, query } = editing({
      query: async <T>(name: string) => (name === 'kernel.plan' ? planAt(version) : fixture('kernel.tree')) as T,
      command: async (call) => {
        version += 1
        return { seq: 9, day_id: 'demo', plan_id: call.plan_id ?? null, version, result: {} }
      },
    })
    render(store, () => usePlanView('p-0102'))
    render(store, usePlanTree)
    await settle()

    await render(store, useEdit).run(MOVE)
    const meanwhile = render(store, () => usePlanView('p-0102'))
    render(store, usePlanTree)
    await settle()

    expect(meanwhile).toMatchObject({ state: 'ready', data: { plan: { version: 2 } } })
    expect(render(store, () => usePlanView('p-0102')).data?.plan?.version).toBe(3)
    expect(query.mock.calls.map(([name]) => name)).toEqual(['kernel.plan', 'kernel.tree', 'kernel.plan', 'kernel.tree'])
  })

  it('shows a changed plan on 409 and reloads it on request', async () => {
    const { store, query } = editing({
      command: () => Promise.reject(new KernelError(409, { reasons: [CONFLICT.reason], conflict: CONFLICT })),
    })

    await render(store, useEdit).run(MOVE)
    const changed = render(store, useEdit)
    changed.reload()
    render(store, () => usePlanView('p-0102'))

    expect(changed).toMatchObject({ state: 'conflict', reasons: [CONFLICT.reason] })
    expect(render(store, useEdit).state).toBe('idle')
    expect(query).toHaveBeenCalledTimes(2)
  })

  it('gives the reasons and violations of a rejected command on 422', async () => {
    const reasons = [{ key: 'manual.move.locked', params: { order_id: 'V-1' } }]
    const { store } = editing({
      command: () => Promise.reject(new KernelError(422, { reasons, violations: [PAST] })),
    })

    await render(store, useEdit).run(MOVE)

    expect(render(store, useEdit)).toMatchObject({ state: 'rejected', reasons, violations: [PAST] })
  })

  it.each([0, 503])('retries a command lost with status %i with the same request id', async (status) => {
    const { store, command } = editing()
    command.mockRejectedValueOnce(new KernelError(status))

    await render(store, useEdit).run(MOVE)
    const lost = render(store, useEdit)
    await lost.retry()

    expect(lost).toMatchObject({ state: 'lost', reasons: [{ key: 'ui.data.unreachable', params: {} }] })
    expect(render(store, useEdit).state).toBe('idle')
    expect(command).toHaveBeenCalledTimes(2)
    expect(command.mock.calls[1]).toEqual(command.mock.calls[0])
    expect(command.mock.calls[0][1]).toMatch(/^[0-9a-f]{32}$/)
  })

  it('sends a second quick edit against the version the first one made', async () => {
    let version = 2
    const { store, command } = editing({
      query: async <T>() => planAt(version) as T,
      command: async (call) => {
        version += 1
        return { seq: version, day_id: 'demo', plan_id: call.plan_id ?? null, version, result: {} }
      },
    })
    const edit = render(store, useEdit)

    await Promise.all([edit.run(MOVE), edit.run(MOVE)])

    expect(command.mock.calls.map(([call]) => call.expected_version)).toEqual([2, 3])
  })

  it('asks for the plan again when the last answer was an error', async () => {
    const { store, command, query } = editing()
    query.mockRejectedValueOnce(new KernelError(0))
    render(store, () => usePlanView('p-0102'))
    await settle()

    await render(store, useEdit).run(MOVE)

    expect(query).toHaveBeenCalledTimes(2)
    expect(command.mock.calls[0][0]).toMatchObject({ expected_version: 2 })
  })

  it('waits for the plan asked after a change before it sends the command', async () => {
    const answers: ((view: PlanView) => void)[] = []
    const { store, command } = editing({ query: <T>() => new Promise<T>((resolve) => answers.push(resolve as never)) })
    render(store, () => usePlanView('p-0102'))

    const sent = render(store, useEdit).run(MOVE)
    await settle()
    store.invalidate()
    answers[0](planAt(2))
    await settle()
    answers[1](planAt(3))
    await sent

    expect(command.mock.calls.map(([call]) => call.expected_version)).toEqual([3])
  })

  it('does not send a command without a project in the link', async () => {
    atUrl('')
    const { store, command } = editing()

    await render(store, useEdit).run(MOVE)

    expect(command).not.toHaveBeenCalled()
    expect(render(store, useEdit)).toMatchObject({ state: 'rejected', reasons: [{ key: 'ui.data.no-day', params: {} }] })
  })
})
