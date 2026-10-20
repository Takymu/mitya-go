// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'

import { DataContext } from '../../src/data/hooks'
import { fixture, fixtureTransport } from '../../src/data/fixture-transport'
import { createDataStore } from '../../src/data/store'
import { setDayMode } from '../../src/day/day-mode'
import { useRealDay } from '../../src/day/use-real-day'
import { realEngineerStates } from '../../src/day/real-day'
import { kernelOf } from '../../src/kernel/useKernel'
import type { PluginStatus } from '../../src/kernel/types'

const kernel = kernelOf({ state: 'on', plugins: [
  { enabled: true, manifest: { id: 'field-sim', provides: ['field-events'] } } as PluginStatus,
  { enabled: true, manifest: { id: 'engineer-link' } } as PluginStatus,
] })
vi.mock('../../src/shell/editor-context', () => ({ useEditor: () => ({ workspace: 'day', kernelDayId: 'demo', kernel }) }))

it('loads transit from the executing plan at the real day clock despite a different plan in the URL', async () => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  window.history.replaceState(null, '', '?day=demo&plan=historical')
  setDayMode('execution')
  const plan = fixture('kernel.plan')
  const visit = { ...plan.routes.E02.visits[0], depart: 540, arrive: 570, start: 570, finish: 600 }
  plan.routes.E01 = { ...plan.routes.E02, engineer_id: 'E01', visits: [visit] }
  plan.plan!.routes.E01 = [visit.order_id]
  const day = { ...fixture('kernel.day'), at_s: 545 * 60, clock_s: 545 * 60 }
  const field = fixture('kernel.field')
  field.engineers.E01.status = { order_id: visit.order_id, status: 'departed', t_s: 540 * 60 }
  const paths = fixture('kernel.paths')
  paths.legs.E01 = [[[0, 0], [0, 6]]]
  const base = fixtureTransport()
  const query = vi.fn(async <T,>(name: string, args: Record<string, unknown>): Promise<T> => {
    if (name === 'kernel.day') return day as T
    if (name === 'kernel.field') return field as T
    if (name === 'kernel.plan') return plan as T
    if (name === 'kernel.paths') return paths as T
    if (name === 'travel-transit.trip') return { trips: [[
      { mode: 'walk', path: [[0, 0], [0, 1]], text: { key: 'travel-transit.walk', params: { minutes: 4 } } },
      { mode: 'bus', path: [[0, 1], [0, 6]], text: { key: 'travel-transit.ride', params: { line: '123', board: 'Школа', wait: 6, minutes: 20 } } },
    ]] } as T
    return base.query<T>(name, args)
  })
  const store = createDataStore({ ...base, query: query as typeof base.query })
  const host = document.createElement('div')
  const root = createRoot(host)
  function Probe() {
    const real = useRealDay()
    const state = real.day === null ? null : realEngineerStates(real.day, real.field, [], real.planned).E01
    return <output>{state?.activity}</output>
  }
  try {
    await act(async () => root.render(<DataContext.Provider value={store}><Probe /></DataContext.Provider>))
    await vi.waitFor(async () => {
      await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)) })
      expect(host.textContent).toBe('Ждёт автобус 123 на «Школа»')
    })
    expect(host.textContent).toBe('Ждёт автобус 123 на «Школа»')
    expect(query).toHaveBeenCalledWith('kernel.plan', { day_id: 'demo', plan_id: day.plan!.id })
    expect(query).toHaveBeenCalledWith('travel-transit.trip', expect.objectContaining({ plan_id: day.plan!.id }))
  } finally {
    act(() => root.unmount())
    setDayMode('simulation')
    window.history.replaceState(null, '', '/')
    vi.unstubAllGlobals()
  }
})
