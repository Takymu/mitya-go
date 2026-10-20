import { useCallback, useEffect, useMemo, useRef } from 'react'

import { dayRange } from './sim'
import { hhmm, minutes } from './time'
import type { Plan, RunningJob, Scenario } from './types'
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
  scenario: Scenario | null
  plan: Plan | null
  kernelDay: boolean
}

export function useDaySimulation({ state, applyEvent, eventReview, run, job, onClock, minClock = null, scenario, plan, kernelDay }: DaySimulationInput) {
  const { history, operationalClock, pauseSimulation } = state
  const initial = kernelDay ? null : state.initial
  const dayId = scenario?.id ?? null

  const [displayFrom, to] = scenario ? dayRange(scenario, plan?.routes ?? []) : [8 * 60, 22 * 60]
  const starts = scenario?.engineers.map((engineer) => minutes(engineer.shift_start)) ?? []
  const eventTimes = initial?.scenario.events.map((event) => minutes(event.time)) ?? []
  const from = Math.floor(Math.min(displayFrom, ...starts, ...eventTimes) / 30) * 30
  const range = useMemo<[number, number]>(() => [from, to], [from, to])
  const clockFloor = minClock !== null && minClock > 0 ? minClock : initial?.execution_time ? minutes(initial.execution_time) : null
  const sim = useSimulation({ range, run: applyEvent, onClock, minClock: clockFloor })
  const simTouched = clockFloor !== null || !!plan?.event || (!kernelDay && history.length > 0) || sim.clock > range[0] || sim.playing
  operationalClock.current = simTouched ? hhmm(sim.clock) : null
  pauseSimulation.current = () => { if (sim.playing) sim.toggle() }

  const source = useRef<{ initial: typeof initial; dayId: typeof dayId; from: number } | null>(null)
  useEffect(() => {
    const previous = source.current
    source.current = { initial, dayId, from }
    const changedDay = previous === null || previous.initial !== initial || previous.dayId !== dayId
    if (!changedDay && (previous.from === from || clockFloor !== null || sim.playing || sim.clock !== previous.from)) {
      return
    }
    eventReview.reviewRef.current?.decide(false)
    const start = clockFloor ?? from
    sim.reset(initial?.scenario.events ?? [], start, initial?.optimized.event_history)
  }, [initial, dayId, from, clockFloor, sim.clock, sim.playing, sim.reset, eventReview.reviewRef])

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
