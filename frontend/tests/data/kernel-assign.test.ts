import { beforeEach, describe, expect, it, vi } from 'vitest'

import { fixtureTransport } from '../../src/data/fixture-transport'
import { createDataStore } from '../../src/data/store'
import { useKernelAssign } from '../../src/data/useKernelAssign'
import { KernelError } from '../../src/kernel/client'
import { atUrl, render } from './render'

beforeEach(() => {
  atUrl('?day=demo&plan=p-0102')
})

describe('kernel assign', () => {
  it('sends manual-edit.move for a plan the kernel owns', async () => {
    const transport = fixtureTransport()
    const command = vi.spyOn(transport, 'command')
    const fallback = vi.fn()
    const assign = render(createDataStore(transport), () => useKernelAssign(fallback))

    await assign('V-1', 'E02', 'best')

    expect(command).toHaveBeenCalledTimes(1)
    expect(command.mock.calls[0][0]).toEqual({
      name: 'manual-edit.move',
      args: { order_id: 'V-1', engineer_id: 'E02', position: 'best' },
      day_id: 'demo',
      plan_id: 'p-0102',
      expected_version: 2,
    })
    expect(fallback).not.toHaveBeenCalled()
  })

  it('sends manual-edit.unassign without an engineer', async () => {
    const transport = fixtureTransport()
    const command = vi.spyOn(transport, 'command')
    const assign = render(createDataStore(transport), () => useKernelAssign(vi.fn()))

    await assign('V-1', null, 'best')

    expect(command.mock.calls[0][0]).toMatchObject({ name: 'manual-edit.unassign', args: { order_id: 'V-1' } })
  })

  it('keeps the old path when the plan is not in the kernel', async () => {
    const fallback = vi.fn(async () => ({ ok: true, text: 'старый путь' }))
    const transport = fixtureTransport({ query: () => Promise.reject(new KernelError(404)) })
    const assign = render(createDataStore(transport), () => useKernelAssign(fallback))

    expect(await assign('V-1', 'E02', 'best')).toEqual({ ok: true, text: 'старый путь' })
    expect(fallback).toHaveBeenCalledWith('V-1', 'E02', 'best')
  })
})
