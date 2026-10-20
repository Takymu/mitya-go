import { orderPoint, pointAlong, startPoint, type LatLon } from './geo'
import { tr } from './i18n/i18n'
import { stopsByOrder } from './derive'
import { engineerName } from './labels'
import type { TripLeg } from './map/usePublicTrips'
import { departureMin, minutes } from './time'
import type { Engineer, EventKind, Order, Plan, PlanEvent, Route, Scenario } from './types'
import type { PlanChanges } from './variant-diff'

export type Speed = 30 | 60 | 120

export interface SimEvent {
  id: string
  event: PlanEvent
  source: 'scenario' | 'added'
  status: 'pending' | 'running' | 'done' | 'rejected' | 'failed'
  error?: string
  summary?: { moved: number; frozen: number; planId: string; seconds: number; added?: string; rejected?: boolean }
  changes?: PlanChanges
  placed?: string
}

export interface Simulation {
  clock: number
  clockLabel: string
  playing: boolean
  speed: Speed
  setSpeed: (speed: Speed) => void
  events: SimEvent[]
  busy: boolean
  resumeIn: number | null
  setClock: (minute: number) => void
  toggle: () => void
  pause: () => void
  reset: (prepared: PlanEvent[], start: number, applied?: PlanEvent[]) => void
  add: (event: PlanEvent) => void
  annotate: (event: PlanEvent, changes: PlanChanges, placed?: string) => void
  range: [number, number]
}

export type SimStatus =
  | 'moving'
  | 'onsite'
  | 'waiting'
  | 'lunch'
  | 'idle'
  | 'done'
  | 'unavailable'
  | 'delayed'

const SIM_STATUSES: SimStatus[] = ['moving', 'onsite', 'waiting', 'lunch', 'idle', 'delayed', 'unavailable', 'done']

export const STATUS_RU = Object.defineProperties(
  {} as Record<SimStatus, string>,
  Object.fromEntries(SIM_STATUSES.map((status) => [status, { enumerable: true, get: () => tr(`ui.day.engineer.${status}`) }])),
)

export function eventKindTitle(kind: EventKind): string {
  return tr(`ui.day.kind.${kind.replaceAll('_', '-')}`)
}

export interface EngineerState {
  engineerId: string
  status: SimStatus
  position: LatLon | null
  orderId: string | null
  until: number | null
  done: number
  total: number
  activity?: string
}

export interface TransitStep {
  kind: 'walk' | 'wait' | 'ride'
  minutes: number
  path: LatLon[]
  mode: string
  line: string
  stop: string
}

export function transitSteps(legs: TripLeg[]): TransitStep[] {
  return legs.flatMap((leg): TransitStep[] => {
    const params = leg.text?.params ?? {}
    const minutes = Number(params.minutes ?? 0)
    if (leg.mode === 'walk') {
      return [{ kind: 'walk', minutes, path: leg.path, mode: leg.mode, line: '', stop: '' }]
    }
    const ride = { mode: leg.mode, line: String(params.line ?? ''), stop: String(params.board ?? ''), path: leg.path }
    return [{ ...ride, kind: 'wait', minutes: Number(params.wait ?? 0) }, { ...ride, kind: 'ride', minutes }]
  })
}

export function transitAt(steps: TransitStep[], share: number): { position: LatLon | null; step: TransitStep } | null {
  const total = steps.reduce((sum, step) => sum + step.minutes, 0)
  if (total <= 0) {
    return null
  }
  let left = Math.min(1, Math.max(0, share)) * total
  for (const step of steps) {
    if (left < step.minutes || step === steps[steps.length - 1]) {
      const position = step.kind === 'wait' ? step.path[0] ?? null : pointAlong(step.path, step.minutes > 0 ? left / step.minutes : 1)
      return { position, step }
    }
    left -= step.minutes
  }
  return null
}

export function transitPhrase(step: TransitStep): string {
  return tr(`ui.day.transit.${step.kind}`, { mode: step.mode, line: step.line, stop: step.stop })
}

export function transitState(legs: TripLeg[] | undefined, share: number): { position: LatLon | null; activity: string } | null {
  const found = transitAt(transitSteps(legs ?? []), share)
  return found && { position: found.position, activity: transitPhrase(found.step) }
}

export interface EngineerMarks {
  unavailableFrom?: number
  delays: { from: number; to: number }[]
}

export function marksFromEvents(events: PlanEvent[]): Record<string, EngineerMarks> {
  const marks: Record<string, EngineerMarks> = {}
  const get = (id: string) => (marks[id] ??= { delays: [] })
  for (const event of events) {
    if (event.type === 'engineer_unavailable') {
      const m = get(event.engineer_id)
      const at = minutes(event.time)
      m.unavailableFrom = Math.min(m.unavailableFrom ?? Infinity, at)
    } else if (event.type === 'engineer_delayed') {
      const at = minutes(event.time)
      get(event.engineer_id).delays.push({ from: at, to: at + event.minutes })
    }
  }
  return marks
}

export function engineerState(
  clock: number,
  engineer: Engineer,
  route: Route | undefined,
  legs: LatLon[][],
  scenario: Scenario,
  orders: Record<string, Order>,
  marks: EngineerMarks | undefined,
  trips: TripLeg[][] = [],
): EngineerState {
  const stops = route?.stops ?? []
  const baseState: EngineerState = {
    engineerId: engineer.id,
    status: 'idle',
    position: startPoint(engineer, scenario),
    orderId: stops[0]?.order_id ?? null,
    until: stops.length ? departureMin(stops[0]) : null,
    done: stops.filter((stop) => minutes(stop.finish) <= clock).length,
    total: stops.length,
  }

  const lunch = route?.break
  const lunchFrom = lunch ? minutes(lunch.start) : 0
  const lunchTo = lunch ? minutes(lunch.finish) : 0
  const lunchMinutesWithin = (from: number, to: number) =>
    lunch ? Math.max(0, Math.min(to, lunchTo) - Math.max(from, lunchFrom)) : 0

  let state: EngineerState = baseState
  for (let i = 0; i < stops.length; i += 1) {
    const stop = stops[i]
    const arrival = minutes(stop.arrival)
    const departure = departureMin(stop)
    const start = minutes(stop.start)
    const finish = minutes(stop.finish)
    const stopPoint = orderPoint(orders[stop.order_id])
    if (clock < departure) {
      break
    }
    if (clock < arrival) {
      const drivingMinutes = arrival - departure - lunchMinutesWithin(departure, arrival)
      const travelShare = drivingMinutes > 0 ? (clock - departure - lunchMinutesWithin(departure, clock)) / drivingMinutes : 1
      const transit = transitState(trips[i], travelShare)
      const position = transit ? transit.position : pointAlong(legs[i] ?? [], travelShare)
      state = { ...baseState, status: 'moving', position: position ?? stopPoint, orderId: stop.order_id, until: arrival, ...transit }
      break
    }
    if (clock < start) {
      state = { ...baseState, status: 'waiting', position: stopPoint, orderId: stop.order_id, until: start }
      break
    }
    if (clock < finish) {
      state = { ...baseState, status: 'onsite', position: stopPoint, orderId: stop.order_id, until: finish }
      break
    }
    const next = stops[i + 1]
    state = {
      ...baseState,
      status: 'idle',
      position: stopPoint,
      orderId: next?.order_id ?? null,
      until: next ? departureMin(next) : null,
    }
  }

  for (const trace of route?.travel_history ?? []) {
    const from = minutes(trace.started_at), to = minutes(trace.finished_at)
    if (clock >= from && clock < to) {
      const arrival = trace.arrived_at ? minutes(trace.arrived_at) : to
      const moving = clock < arrival
      state = { ...baseState, status: moving ? 'moving' : 'waiting', position: pointAlong(trace.path, moving ? (clock - from - lunchMinutesWithin(from, clock)) / Math.max(1, arrival - from - lunchMinutesWithin(from, arrival)) : 1), until: moving ? arrival : to }
      break
    }
    if (clock >= to && !stops.some((stop) => departureMin(stop) >= to && departureMin(stop) <= clock)) {
      state = { ...state, position: trace.path[trace.path.length - 1] ?? state.position }
    }
  }

  if (!stops.length || clock >= minutes(stops[stops.length - 1].finish)) {
    if (clock >= minutes(engineer.shift_end)) {
      state = { ...state, status: 'done', orderId: null, until: null }
    }
  }

  if (lunch && clock >= lunchFrom && clock < lunchTo && state.status !== 'onsite') {
    state = { ...state, status: 'lunch', until: lunchTo }
  }

  if (marks) {
    const delay = marks.delays.find((period) => clock >= period.from && clock < period.to)
    if (delay && state.status !== 'onsite') {
      state = { ...state, status: 'delayed', until: delay.to }
    }
    if (marks.unavailableFrom !== undefined && clock >= marks.unavailableFrom && state.status !== 'onsite') {
      state = { ...state, status: 'unavailable', until: null }
    }
  }
  return state
}

export function dayRange(scenario: Scenario, routes: Route[]): [number, number] {
  const departures = routes.flatMap((route) => route.stops.length ? [departureMin(route.stops[0])] : [])
  const starts = scenario.engineers.map((e) => minutes(e.shift_start))
  const ends = scenario.engineers.map((e) => minutes(e.shift_end))
  const finishes = routes.flatMap((route) => [...route.stops.map((stop) => minutes(stop.finish)), ...(route.end_time ? [minutes(route.end_time)] : [])])
  const from = departures.length ? Math.min(...departures) : starts.length ? Math.min(...starts) : 9 * 60
  const to = ends.length || finishes.length ? Math.max(...ends, ...finishes) : 18 * 60
  return [Math.floor(from / 30) * 30, Math.ceil(to / 30) * 30]
}

export function placedLabel(event: PlanEvent, plan: Plan, scenario: Scenario): string | undefined {
  if (event.type !== 'urgent_order' && event.type !== 'new_order') {
    return undefined
  }
  const ref = stopsByOrder(plan)[event.order.id]
  if (!ref) {
    return tr('ui.day.event.not-placed', { order: event.order.id })
  }
  return tr('ui.day.event.placed', { order: event.order.id, name: engineerName(scenario.engineers, ref.engineerId), time: ref.stop.start })
}

export function describeEvent(event: PlanEvent, scenario: Scenario): string {
  switch (event.type) {
    case 'urgent_order':
    case 'new_order':
      return event.order.district ? tr('ui.day.event.order-in', { id: event.order.id, district: event.order.district }) : event.order.id
    case 'cancel_order':
      return tr('ui.day.event.order', { id: event.order_id })
    case 'engineer_unavailable':
      return engineerName(scenario.engineers, event.engineer_id)
    case 'engineer_delayed':
      return tr('ui.day.event.delay', { name: engineerName(scenario.engineers, event.engineer_id), minutes: event.minutes })
  }
}
