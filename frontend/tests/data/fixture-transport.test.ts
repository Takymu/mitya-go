import { afterEach, describe, expect, it, vi } from 'vitest'
import { KernelError } from '../../src/kernel/client'
import { fixture, fixtureTransport } from '../../src/data/fixture-transport'
import { createDataStore } from '../../src/data/store'
import { useCompute } from '../../src/data/useCompute'
import { useEdit } from '../../src/data/useEdit'
import { atUrl, render, settle } from './render'

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('fixture transport', () => {
  it('answers each read with a fresh copy of its fixture', async () => {
    const transport = fixtureTransport()
    const first = await transport.query<{ day: { title: string } }>('kernel.plan', { day_id: 'demo' })
    first.day.title = 'changed'

    expect(await transport.query('kernel.plan', { day_id: 'demo' })).toEqual(fixture('kernel.plan'))
    expect(fixture('kernel.plan').day.title).not.toBe('changed')
  })

  it('refuses a query it has no fixture for as the kernel does', async () => {
    const error = await fixtureTransport()
      .query('reachability.zone', {})
      .catch((caught: unknown) => caught)

    expect(error).toBeInstanceOf(KernelError)
    expect(error).toMatchObject({ status: 422, reasons: [{ key: 'kernel.query.unknown', params: { name: 'reachability.zone' } }] })
  })

  it('rejects a query with an unknown kernel day or plan id', async () => {
    const transport = fixtureTransport()
    const missingDay = await transport.query('kernel.day', { day_id: 'demo-legacy' }).catch((caught: unknown) => caught)
    const missingPlan = await transport.query('kernel.plan', { day_id: 'demo', plan_id: 'p-9999' }).catch((caught: unknown) => caught)

    expect(missingDay).toMatchObject({ status: 404, reasons: [{ key: 'kernel.day.missing', params: { day: 'demo-legacy' } }] })
    expect(missingPlan).toMatchObject({ status: 404, reasons: [{ key: 'kernel.plan.missing', params: { plan: 'p-9999' } }] })
  })

  it('lets a screen edit the fixture plan and finish a calculation without the backend', async () => {
    atUrl('?day=demo&plan=p-0102')
    const store = createDataStore(fixtureTransport())

    const committed = await render(store, useEdit).run({ name: 'manual.move' })
    await render(store, () => useCompute({ day_id: 'demo' })).start()
    await settle()

    expect(committed).toMatchObject({ plan_id: 'p-0102', version: 3 })
    expect(render(store, () => useCompute({ day_id: 'demo' }))).toMatchObject({ state: 'done', planId: 'p-0102' })
  })
})
