import { useCallback, useEffect, useMemo } from 'react'

import { dayRange } from './sim'
import { hhmm, minutes } from './time'
import type { RunningJob } from './types'
import type { useEventApply } from './useEventApply'
import type { useEventReview } from './useEventReview'
import type { PlanState } from './usePlanState'
import { useSimulation } from './useSimulation'

interface DaySimulationInput {
  state: PlanState
  applyEvent: ReturnType<typeof useEventApply>
  eventReview: ReturnType<typeof useEventReview>
  run: (continueDay: boolean) => Promise<void>
  job: RunningJob | null
  onClock?: (minute: number) => void
  minClock?: number | null
}

export function useDaySimulation({ state, applyEvent, eventReview, run, job, onClock, minClock = null }: DaySimulationInput) {
  const { initial, plan, history, operationalClock, pauseSimulation } = state

  const range = useMemo<[number, number]>(
    () => (initial ? dayRange(initial.scenario, initial.optimized.routes) : [8 * 60, 22 * 60]),
    [initial],
  )
  const sim = useSimulation({ range, run: applyEvent, onClock, minClock })
  const simTouched = !!plan?.event || history.length > 0 || sim.clock > range[0] || sim.playing
  operationalClock.current = simTouched ? hhmm(sim.clock) : null
  pauseSimulation.current = () => { if (sim.playing) sim.toggle() }

  useEffect(() => {
    eventReview.reviewRef.current?.decide(false)
    sim.reset(initial?.scenario.events ?? [], initial?.execution_time ? minutes(initial.execution_time) : range[0], initial?.optimized.event_history)
  }, [initial, range, sim.reset])

  const resetToInitial = useCallback(async () => {
    eventReview.reviewRef.current?.decide(false)
    await run(false)
  }, [run, eventReview.reviewRef])

  useEffect(() => {
    if (job && sim.playing) {
      sim.toggle()
    }
  }, [job, sim.playing, sim.toggle])

  return { sim, simTouched, resetToInitial }
}
