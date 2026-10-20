import { useMemo } from 'react'
import { usePaths, usePlanView } from '../data/hooks'
import type { EngineerView, PathsView, PlanView, Point, Route, Visit } from '../kernel/types'
import { pointAlong, type LatLon } from '../geo'
import type { EngineerState, SimStatus } from '../sim'
import { useUrlState } from '../state/useUrlState'

export interface CursorStates {
  engineers: Record<string, EngineerState>
  pendingOrders: Set<string>
}

export type CursorPlan = Pick<PlanView, 'engineers' | 'orders' | 'routes'>

export type CursorLegs = PathsView['legs']

const CURSOR_STATUSES: SimStatus[] = ['moving', 'onsite', 'waiting', 'lunch', 'idle', 'done']
const NO_LEGS: CursorLegs = {}

export function useCursorStates(at: number | null): CursorStates | null {
  const [{ plan }] = useUrlState()
  const { data } = usePlanView(plan)
  const legs = usePaths(plan).data?.legs ?? NO_LEGS

  return useMemo(() => (at === null || data === null ? null : cursorStates(data, at, legs)), [at, data, legs])
}

export function cursorStates(plan: CursorPlan, at: number, legs: CursorLegs = NO_LEGS): CursorStates {
  const points = new Map(plan.orders.map((order) => [order.id, latLon(order.point)]))

  const engineers: Record<string, EngineerState> = {}
  const pendingOrders = new Set<string>()
  for (const engineer of plan.engineers) {
    const route = plan.routes[engineer.id]
    engineers[engineer.id] = engineerAt(at, engineer, route, points, legs[engineer.id] ?? [])
    for (const visit of route?.visits ?? []) {
      if (visit.depart > at) {
        pendingOrders.add(visit.order_id)
      }
    }
  }

  return { engineers, pendingOrders }
}

export function countStatuses(engineers: Record<string, EngineerState>): [SimStatus, number][] {
  const counts = new Map<SimStatus, number>()
  for (const state of Object.values(engineers)) {
    counts.set(state.status, (counts.get(state.status) ?? 0) + 1)
  }

  return CURSOR_STATUSES.map((status) => [status, counts.get(status) ?? 0])
}

function engineerAt(at: number, engineer: EngineerView, route: Route | undefined, points: Map<string, LatLon | null>, legs: LatLon[][]): EngineerState {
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

  const state = onRoute(at, base, visits, points, legs)
  const shiftOver = engineer.window !== null && at >= engineer.window.end && base.done === base.total
  if (shiftOver) {
    return { ...state, status: 'done', orderId: null, until: null }
  }
  const breakSpan = route?.break_span ?? null
  if (breakSpan !== null && at >= breakSpan[0] && at < breakSpan[1] && state.status !== 'onsite') {
    return { ...state, status: 'lunch', until: breakSpan[1] }
  }

  return state
}

function onRoute(at: number, base: EngineerState, visits: Visit[], points: Map<string, LatLon | null>, legs: LatLon[][]): EngineerState {
  let state = base
  for (const [index, visit] of visits.entries()) {
    const point = points.get(visit.order_id) ?? null
    if (at < visit.depart) {
      return state
    }
    if (at < visit.arrive) {
      const share = (at - visit.depart) / (visit.arrive - visit.depart)
      const position = pointAlong(legs[index] ?? [], share) ?? between(state.position, point, share)
      return { ...base, status: 'moving', position, orderId: visit.order_id, until: visit.arrive }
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
