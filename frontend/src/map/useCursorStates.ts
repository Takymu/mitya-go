import { useMemo } from 'react'
import { useDayView, usePaths, usePlanView } from '../data/hooks'
import type { EngineerView, Event, PathsView, PlanView, Point, Route, Visit } from '../kernel/types'
import { pointAlong, type LatLon } from '../geo'
import { transitState, type EngineerState, type SimStatus } from '../sim'
import { useUrlState } from '../state/useUrlState'
import { usePublicTrips, type TripAnswer, type TripLeg } from './usePublicTrips'

export interface CursorStates {
  engineers: Record<string, EngineerState>
  pendingOrders: Set<string>
}

export type CursorPlan = Pick<PlanView, 'engineers' | 'orders' | 'routes'>

export type CursorLegs = PathsView['legs']

const CURSOR_STATUSES: SimStatus[] = ['moving', 'onsite', 'waiting', 'lunch', 'idle', 'delayed', 'unavailable', 'done']
const NO_LEGS: CursorLegs = {}
const NO_EVENTS: Event[] = []

export function useCursorStates(at: number | null, planId?: string | null): CursorStates | null {
  const [url] = useUrlState()
  const { day } = url
  const plan = planId === undefined ? url.plan : planId
  const { data } = usePlanView(plan)
  const legs = usePaths(plan).data?.legs ?? NO_LEGS
  const watching = at !== null
  const events = useDayView(watching ? day : null, null).data?.events ?? NO_EVENTS
  const publicLegs = useMemo(
    () => (watching ? Object.fromEntries(Object.entries(legs).filter(([id]) => data?.engineers.some((e) => e.id === id && e.mode === 'public'))) : NO_LEGS),
    [watching, legs, data],
  )
  const trips = usePublicTrips(publicLegs, day, plan)

  return useMemo(() => (at === null || data === null ? null : cursorStates(data, at, legs, trips, events)), [at, data, legs, trips, events])
}

export function cursorStates(plan: CursorPlan, at: number, legs: CursorLegs = NO_LEGS, trips: Record<string, TripAnswer> = {}, events: Event[] = NO_EVENTS): CursorStates {
  const points = new Map(plan.orders.map((order) => [order.id, latLon(order.point)]))

  const engineers: Record<string, EngineerState> = {}
  const pendingOrders = new Set<string>()
  for (const engineer of plan.engineers) {
    const route = plan.routes[engineer.id]
    const state = engineerAt(at, engineer, route, points, legs[engineer.id] ?? [], trips[engineer.id]?.trips ?? [])
    engineers[engineer.id] = availabilityAt(state, at, events)
    for (const visit of route?.visits ?? []) {
      if (visit.depart > at) {
        pendingOrders.add(visit.order_id)
      }
    }
  }

  return { engineers, pendingOrders }
}

function availabilityAt(state: EngineerState, at: number, events: Event[]): EngineerState {
  if (state.status === 'onsite') {
    return state
  }
  let until: number | null = null
  for (const event of events) {
    if (event.data.engineer_id !== state.engineerId || event.at > at) {
      continue
    }
    if (event.kind === 'engineer-unavailable') {
      return { ...state, status: 'unavailable', until: null }
    }
    if (event.kind === 'engineer-delayed' && typeof event.data.minutes === 'number') {
      const end = event.at + event.data.minutes
      if (at < end) {
        until = Math.max(until ?? end, end)
      }
    }
  }

  return until === null ? state : { ...state, status: 'delayed', until }
}

export function countStatuses(engineers: Record<string, EngineerState>): [SimStatus, number][] {
  const counts = new Map<SimStatus, number>()
  for (const state of Object.values(engineers)) {
    counts.set(state.status, (counts.get(state.status) ?? 0) + 1)
  }

  return CURSOR_STATUSES.map((status) => [status, counts.get(status) ?? 0])
}

function engineerAt(at: number, engineer: EngineerView, route: Route | undefined, points: Map<string, LatLon | null>, legs: LatLon[][], trips: TripLeg[][]): EngineerState {
  const visits = route?.visits ?? []
  const start = latLon(engineer.start)
  const base: EngineerState = {
    engineerId: engineer.id,
    status: 'idle',
    position: start,
    orderId: visits[0]?.order_id ?? null,
    until: visits[0]?.depart ?? null,
    done: visits.filter((visit) => visit.finish <= at).length,
    total: visits.length,
  }

  const breakSpan = route?.break_span ?? null
  const state = onRoute(at, base, visits, points, legs, trips, breakSpan)
  const shiftOver = engineer.window !== null && at >= engineer.window.end && base.done === base.total
  if (shiftOver) {
    return { ...state, status: 'done', orderId: null, until: null }
  }
  if (breakSpan !== null && at >= breakSpan[0] && at < breakSpan[1] && state.status !== 'onsite') {
    return { ...state, status: 'lunch', until: breakSpan[1] }
  }

  return state
}

function onRoute(at: number, base: EngineerState, visits: Visit[], points: Map<string, LatLon | null>, legs: LatLon[][], trips: TripLeg[][], breakSpan: [number, number] | null): EngineerState {
  let state = base
  for (const [index, visit] of visits.entries()) {
    const point = points.get(visit.order_id) ?? null
    if (at < visit.depart) {
      return state
    }
    if (at < visit.arrive) {
      const pause = (end: number) => breakSpan === null ? 0 : Math.max(0, Math.min(end, breakSpan[1]) - Math.max(visit.depart, breakSpan[0]))
      const travel = visit.arrive - visit.depart - pause(visit.arrive)
      const share = travel > 0 ? (at - visit.depart - pause(at)) / travel : 1
      const transit = transitState(trips[index], share)
      const position = (transit ? transit.position : pointAlong(legs[index] ?? [], share)) ?? between(state.position, point, share)
      return { ...base, status: 'moving', position, orderId: visit.order_id, until: visit.arrive, ...transit }
    }
    if (at < visit.start) {
      return { ...base, status: 'waiting', position: point, orderId: visit.order_id, until: visit.start }
    }
    if (at < visit.finish) {
      return { ...base, status: 'onsite', position: point, orderId: visit.order_id, until: visit.finish }
    }
    const next = visits[index + 1]
    state = { ...base, position: point, orderId: next?.order_id ?? null, until: next?.depart ?? null }
  }

  return state
}

function between(from: LatLon | null, to: LatLon | null, share: number): LatLon | null {
  if (from === null || to === null) {
    return to ?? from
  }

  return [from[0] + (to[0] - from[0]) * share, from[1] + (to[1] - from[1]) * share]
}

function latLon(point: Point | null): LatLon | null {
  return point === null ? null : [point.lat, point.lon]
}
