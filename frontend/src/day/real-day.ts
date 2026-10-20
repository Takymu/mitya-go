import type { LatLon } from '../geo'
import type { DayView, FieldEngineer, FieldView, PathsView, Route } from '../kernel/types'
import type { EngineerState, SimStatus } from '../sim'
import type { Route as DisplayRoute } from '../types'

export const STALE_AFTER_MIN = 5

const FIELD_STATUSES: Record<string, SimStatus> = {
  departed: 'moving',
  arrived: 'waiting',
  started: 'onsite',
  finished: 'idle',
  interrupted: 'waiting',
}

export interface MarkAge {
  minutes: number | null
  stale: boolean
}

export interface FieldRow {
  engineerId: string
  status: SimStatus
  position: LatLon | null
  address: string
  orderId: string | null
  lastSeenS: number | null
  mark: MarkAge
}

export function realEngineerState(engineerId: string, field: FieldEngineer | undefined, actual: Route | undefined, total: number, planned?: EngineerState): EngineerState {
  const finished = new Set(actual?.visits.filter((visit) => visit.finished).map((visit) => visit.order_id)).size

  return {
    engineerId,
    status: fieldStatus(field),
    position: latestMark(field),
    orderId: field?.status?.order_id ?? null,
    until: null,
    done: finished,
    total,
    activity: fieldStatus(field) === 'moving' && planned?.status === 'moving' && planned.orderId === field?.status?.order_id ? planned.activity : undefined,
  }
}

export function realEngineerStates(day: DayView, field: FieldView | null, routes: DisplayRoute[] = [], planned: Record<string, EngineerState> = {}): Record<string, EngineerState> {
  const states: Record<string, EngineerState> = {}
  const totals = new Map(routes.map((route) => [route.engineer_id, new Set(route.stops.map((stop) => stop.order_id)).size]))
  for (const engineerId of Object.keys(day.engineers)) {
    const actual = day.actual[engineerId]
    states[engineerId] = realEngineerState(engineerId, field?.engineers[engineerId], actual, totals.get(engineerId) ?? 0, planned[engineerId])
  }
  for (const [engineerId, facts] of Object.entries(field?.engineers ?? {})) {
    states[engineerId] ??= realEngineerState(engineerId, facts, day.actual[engineerId], totals.get(engineerId) ?? 0, planned[engineerId])
  }
  return states
}

export function markAge(nowS: number, lastSeenS: number | null): MarkAge {
  if (lastSeenS === null) {
    return { minutes: null, stale: false }
  }
  const silenceS = Math.max(0, nowS - lastSeenS)
  return { minutes: Math.max(1, Math.floor(silenceS / 60)), stale: silenceS > STALE_AFTER_MIN * 60 }
}

export function fieldRows(day: DayView, field: FieldView | null, addressOf: (orderId: string) => string): FieldRow[] {
  const ids = new Set([...Object.keys(day.engineers), ...Object.keys(field?.engineers ?? {})])
  const rows = [...ids].map((engineerId): FieldRow => {
    const facts = field?.engineers[engineerId]
    const lastSeenS = facts?.last_mark_s ?? null
    const orderId = facts?.status?.order_id ?? null
    return {
      engineerId,
      status: fieldStatus(facts),
      position: latestMark(facts),
      address: orderId === null ? '' : addressOf(orderId),
      orderId,
      lastSeenS,
      mark: markAge(day.at_s, lastSeenS),
    }
  })
  return rows.sort((a, b) => (b.lastSeenS ?? -1) - (a.lastSeenS ?? -1) || a.engineerId.localeCompare(b.engineerId))
}

export function fieldPaths(field: FieldView | null): PathsView | null {
  if (field === null) {
    return null
  }
  const legs: PathsView['legs'] = {}
  const estimated: PathsView['estimated'] = {}
  for (const [engineerId, facts] of Object.entries(field.engineers)) {
    if (facts.marks.length === 0) {
      continue
    }
    legs[engineerId] = [facts.marks.map((mark) => [mark.lat, mark.lon] as LatLon)]
    estimated[engineerId] = [false]
  }

  return Object.keys(legs).length === 0 ? null : { plan: null, legs, detours: {}, estimated }
}

export function completedActual(day: DayView | null): Set<string> {
  const done = new Set<string>()
  for (const route of Object.values(day?.actual ?? {})) {
    for (const visit of route.visits) {
      if (visit.finished) {
        done.add(visit.order_id)
      }
    }
  }
  return done
}

function fieldStatus(field: FieldEngineer | undefined): SimStatus {
  const status = field?.status?.status
  return status === undefined ? 'idle' : FIELD_STATUSES[status] ?? 'idle'
}

function latestMark(field: FieldEngineer | undefined): LatLon | null {
  const mark = field?.marks.at(-1)
  return mark === undefined ? null : [mark.lat, mark.lon]
}
