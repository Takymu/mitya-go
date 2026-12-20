// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'

import { useDaySimulation } from '../src/useDaySimulation'
import type { PlanEvent } from '../src/types'

type Input = Parameters<typeof useDaySimulation>[0]

it.each(['10:00', '08:15'])('processes a prepared %s emergency before the first departure', async (time) => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  const event = { type: 'urgent_order', time, order: { id: 'urgent-1' } } as PlanEvent
  const scenario = { id: 'late-departure', engineers: [{ id: 'E1', shift_start: '09:00', shift_end: '18:00' }], events: [event] }
  const plan = { id: 'plan', routes: [{ engineer_id: 'E1', stops: [{ departure: '13:00', start: '13:30', finish: '14:00' }] }] }
  const applyEvent = vi.fn(async () => undefined)
  const input = {
    state: { initial: { scenario, optimized: plan }, history: [], operationalClock: { current: null }, pauseSimulation: { current: () => undefined } },
    scenario, plan, kernelDay: false, applyEvent,
    eventReview: { reviewRef: { current: null } }, run: async () => undefined, job: null,
  } as unknown as Input
  let result: ReturnType<typeof useDaySimulation>
  function Probe() {
    result = useDaySimulation(input)
    return <output>{result.sim.clockLabel}:{result.sim.events[0]?.status}</output>
  }
  const host = document.createElement('div')
  const root = createRoot(host)
  try {
    await act(async () => root.render(<Probe />))
    expect(result!.sim.events[0].status).toBe('pending')
    expect(result!.sim.clock).toBe(time === '10:00' ? 540 : 480)
    await act(async () => result!.sim.setClock(780))
    expect(applyEvent).toHaveBeenCalledTimes(1)
    expect(applyEvent).toHaveBeenCalledWith(event)
    expect(host.textContent).toBe(`${time}:done`)
  } finally {
    await act(async () => root.unmount())
  }
})
