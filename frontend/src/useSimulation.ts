import { useCallback, useEffect, useRef, useState } from 'react'

import type { SimEvent, Simulation, Speed } from './sim'
import { hhmm, minutes } from './time'
import type { PlanEvent } from './types'
import type { PlanChanges } from './variant-diff'

const MIN_CLOCK_STEP_MINUTES = 0.25
const MAX_FRAME_INTERVAL_SECONDS = 0.066
const RESUME_COUNTDOWN_SECONDS = 3

export function eventId(event: PlanEvent): string {
  if (event.type === 'urgent_order') {
    return `urgent:${event.order.id}`
  }
  if (event.type === 'new_order') {
    return `new:${event.order.id}`
  }
  if (event.type === 'cancel_order') {
    return `cancel:${event.order_id}`
  }
  if (event.type === 'engineer_delayed') {
    return `delay:${event.engineer_id}:${event.time}`
  }
  return `off:${event.engineer_id}`
}

interface Options {
  range: [number, number]
  run: (event: PlanEvent) => Promise<SimEvent['summary']>
  onClock?: (minute: number) => void
  minClock?: number | null
}

export function useSimulation({ range, run, onClock, minClock = null }: Options): Simulation {
  const floor = minClock !== null && minClock > 0 ? minClock : range[0]
  const [clock, setClockState] = useState(floor)
  const [playing, setPlaying] = useState(false)
  const [speed, setSpeed] = useState<Speed>(60)
  const [events, setEvents] = useState<SimEvent[]>([])
  const [resumeIn, setResumeIn] = useState<number | null>(null)

  const clockRef = useRef(clock)
  const eventsRef = useRef(events)
  const runningRef = useRef(false)
  const wasPlayingRef = useRef(false)
  const runRef = useRef(run)
  const playingRef = useRef(playing)
  const onClockRef = useRef(onClock)
  const minClockRef = useRef(floor)
  const generationRef = useRef(0)
  clockRef.current = clock
  playingRef.current = playing
  onClockRef.current = onClock
  minClockRef.current = floor
  eventsRef.current = events
  runRef.current = run

  const reset = useCallback((prepared: PlanEvent[], start: number, applied: PlanEvent[] = []) => {
    generationRef.current += 1
    setPlaying(false)
    setResumeIn(null)
    setClockState(start)
    clockRef.current = start
    const appliedIds = new Set(applied.map(eventId))
    const list: SimEvent[] = [...prepared.filter((event) => !appliedIds.has(eventId(event))), ...applied]
      .map((event) => ({ id: eventId(event), event, source: 'scenario' as const, status: appliedIds.has(eventId(event)) ? 'done' as const : minutes(event.time) < start ? 'rejected' as const : 'pending' as const }))
      .sort((a, b) => minutes(a.event.time) - minutes(b.event.time))
    setEvents(list)
    eventsRef.current = list
  }, [])

  const fire = useCallback(async (item: SimEvent) => {
    const generation = generationRef.current
    const settle = (patch: Partial<SimEvent>) => {
      if (generation !== generationRef.current) {
        return
      }
      setEvents((list) => list.map((e) => (e.id === item.id ? { ...e, ...patch } : e)))
      if (wasPlayingRef.current) {
        setResumeIn(RESUME_COUNTDOWN_SECONDS)
      }
    }
    runningRef.current = true
    onClockRef.current?.(clockRef.current)
    setEvents((list) => list.map((e) => (e.id === item.id ? { ...e, status: 'running' } : e)))
    try {
      const summary = await runRef.current(item.event)
      settle({ status: summary?.rejected ? 'rejected' : 'done', summary })
    } catch (err) {
      settle({ status: 'failed', error: (err as Error).message })
    } finally {
      runningRef.current = false
    }
  }, [])

  const setClock = useCallback(
    (target: number, fromPlayback = false) => {
      if (runningRef.current) {
        return
      }
      const boundedTarget = Math.max(minClockRef.current, Math.min(range[1], target))
      const nextPendingEvent = eventsRef.current
        .filter((event) => event.status === 'pending' && minutes(event.event.time) <= boundedTarget)
        .sort((a, b) => minutes(a.event.time) - minutes(b.event.time))[0]
      if (nextPendingEvent) {
        const eventClock = Math.max(minutes(nextPendingEvent.event.time), Math.min(clockRef.current, boundedTarget))
        clockRef.current = eventClock
        setClockState(eventClock)
        wasPlayingRef.current = fromPlayback
        setPlaying(false)
        void fire(nextPendingEvent)
        return
      }
      clockRef.current = boundedTarget
      setClockState(boundedTarget)
      if (!fromPlayback || boundedTarget >= range[1]) {
        onClockRef.current?.(boundedTarget)
      }
      if (boundedTarget >= range[1]) {
        setPlaying(false)
      }
    },
    [range, fire],
  )

  useEffect(() => {
    if (runningRef.current || clockRef.current >= floor) {
      return
    }
    clockRef.current = floor
    setClockState(floor)
  }, [floor])

  useEffect(() => {
    if (!playing) {
      return
    }
    let frame = 0
    let lastFrameAt = performance.now()
    let accumulatedMinutes = 0
    const tick = (now: number) => {
      const elapsedSeconds = (now - lastFrameAt) / 1000
      lastFrameAt = now
      accumulatedMinutes += (elapsedSeconds * speed) / 60
      if (accumulatedMinutes >= MIN_CLOCK_STEP_MINUTES || elapsedSeconds > MAX_FRAME_INTERVAL_SECONDS) {
        setClock(clockRef.current + accumulatedMinutes, true)
        accumulatedMinutes = 0
      }
      frame = requestAnimationFrame(tick)
    }
    frame = requestAnimationFrame(tick)
    return () => cancelAnimationFrame(frame)
  }, [playing, speed, setClock])

  useEffect(() => {
    if (runningRef.current) {
      return
    }
    const dueEvent = events.find((event) => event.status === 'pending' && minutes(event.event.time) <= clockRef.current)
    if (dueEvent) {
      wasPlayingRef.current = playing
      setPlaying(false)
      void fire(dueEvent)
    }
  }, [events, fire, playing])

  useEffect(() => {
    if (resumeIn === null) {
      return
    }
    if (resumeIn <= 0) {
      setResumeIn(null)
      setPlaying(true)
      return
    }
    const timer = window.setTimeout(() => setResumeIn((v) => (v === null ? null : v - 1)), 1000)
    return () => window.clearTimeout(timer)
  }, [resumeIn])

  const add = useCallback((event: PlanEvent) => {
    const item: SimEvent = { id: eventId(event), event, source: 'added', status: 'pending' }
    setEvents((list) => [...list.filter((e) => e.id !== item.id), item].sort((a, b) => minutes(a.event.time) - minutes(b.event.time)))
  }, [])

  const annotate = useCallback((event: PlanEvent, changes: PlanChanges, placed?: string) => {
    const id = eventId(event)
    setEvents((list) => list.map((item) => (item.id === id ? { ...item, changes, placed } : item)))
  }, [])

  const toggle = useCallback(() => {
    setResumeIn(null)
    if (runningRef.current) {
      return
    }
    if (playingRef.current) {
      onClockRef.current?.(clockRef.current)
    }
    setPlaying((p) => {
      if (!p && clockRef.current >= range[1]) {
        clockRef.current = Math.max(range[0], minClockRef.current)
        setClockState(clockRef.current)
      }
      return !p
    })
  }, [range])

  const pause = useCallback(() => {
    setResumeIn(null)
    setPlaying(false)
  }, [])

  return {
    clock,
    clockLabel: hhmm(Math.floor(clock)),
    playing,
    speed,
    setSpeed,
    events,
    busy: events.some((e) => e.status === 'running'),
    resumeIn,
    setClock: (t: number) => {
      setResumeIn(null)
      setClock(t)
    },
    toggle,
    pause,
    reset,
    add,
    annotate,
    range,
  }
}
