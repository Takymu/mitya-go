import { changesFromDiff, stopsByOrder, type EventChanges } from './derive'
import { tr } from './i18n/i18n'
import { km } from './labels'
import { minutes } from './time'
import type { Change, Metrics, Plan } from './types'

export type DiffKey = 'assigned' | 'engineers' | 'distance' | 'late' | 'moved'

export const metricValue = (m: Metrics, key: DiffKey): number | null =>
  ({
    assigned: m.assigned,
    engineers: m.engineers_used,
    distance: Math.round(m.distance_total_km),
    late: m.late_risk,
    moved: m.rescheduled,
  })[key]

export interface Verdict {
  pros: string[]
  cons: string[]
}

const NO_VERDICT: Verdict = { pros: [], cons: [] }

const pro = (key: string, count: number | string): Verdict => ({ pros: [tr(`ui.day.verdict.${key}`, { count })], cons: [] })

const con = (key: string, count: number | string): Verdict => ({ pros: [], cons: [tr(`ui.day.verdict.${key}`, { count })] })

function coveragePhrase(delta: number): Verdict {
  const count = Math.abs(delta)
  if (delta > 0) {
    return pro('orders-more', count)
  }
  return con('orders-less', count)
}

function engineersPhrase(delta: number, coverageHeld: boolean): Verdict {
  const count = Math.abs(delta)
  if (delta > 0) {
    return con('engineers-more', count)
  }
  if (!coverageHeld) {
    return NO_VERDICT
  }
  return pro('engineers-less', count)
}

function distancePhrase(delta: number, objectiveHeld: boolean): Verdict {
  const distance = km(Math.abs(delta), 0)
  if (delta > 0) {
    return con('km-longer', distance)
  }
  return objectiveHeld ? pro('km-shorter', distance) : NO_VERDICT
}

function latePhrase(delta: number, coverageHeld: boolean): Verdict {
  const count = Math.abs(delta)
  if (delta > 0) {
    return con('late-more', count)
  }
  return coverageHeld ? pro('late-less', count) : NO_VERDICT
}

function movedPhrase(delta: number, coverageHeld: boolean): Verdict {
  const count = Math.abs(delta)
  if (delta > 0) {
    return con('moved-more', count)
  }
  return coverageHeld ? pro('moved-less', count) : NO_VERDICT
}

export function verdictAgainst(m: Metrics, reference: Metrics): Verdict {
  const delta = (key: DiffKey) => {
    const after = metricValue(m, key)
    const before = metricValue(reference, key)
    return after === null || before === null ? 0 : after - before
  }
  const coverageHeld = delta('assigned') >= 0
  const objectiveHeld = coverageHeld && delta('engineers') <= 0
  const parts: Verdict[] = []
  if (delta('assigned') !== 0) {
    parts.push(coveragePhrase(delta('assigned')))
  }
  if (delta('engineers') !== 0) {
    parts.push(engineersPhrase(delta('engineers'), coverageHeld))
  }
  if (delta('distance') !== 0) {
    parts.push(distancePhrase(delta('distance'), objectiveHeld))
  }
  if (delta('late') !== 0) {
    parts.push(latePhrase(delta('late'), coverageHeld))
  }
  if (delta('moved') !== 0) {
    parts.push(movedPhrase(delta('moved'), coverageHeld))
  }
  return {
    pros: parts.flatMap((part) => part.pros),
    cons: parts.flatMap((part) => part.cons),
  }
}

const routeSequences = (plan: Plan) => new Map(plan.routes.map((route) => [route.engineer_id, route.stops.map((stop) => stop.order_id).join(',')]))

function visitChanges(before: Plan, after: Plan): Change[] {
  const stopsBefore = stopsByOrder(before)
  const stopsAfter = stopsByOrder(after)
  return Object.keys(stopsAfter)
    .filter((id) => stopsBefore[id])
    .map((id) => ({
      order_id: id,
      from_engineer: stopsBefore[id].engineerId,
      to_engineer: stopsAfter[id].engineerId,
      from_seq: stopsBefore[id].position,
      to_seq: stopsAfter[id].position,
      from_start: stopsBefore[id].stop.start,
      to_start: stopsAfter[id].stop.start,
    }))
    .filter((c) => c.from_engineer !== c.to_engineer || c.from_seq !== c.to_seq || c.from_start !== c.to_start)
}

export function changesBetween(before: Plan, after: Plan): EventChanges {
  const stopsBefore = stopsByOrder(before)
  const stopsAfter = stopsByOrder(after)
  const sequencesBefore = routeSequences(before)
  const sequencesAfter = routeSequences(after)
  const engineers = new Set([...sequencesBefore.keys(), ...sequencesAfter.keys()])
  return changesFromDiff(
    {
      changed: visitChanges(before, after),
      added: Object.keys(stopsAfter).filter((id) => !stopsBefore[id]),
      removed: [],
      newly_unassigned: Object.keys(stopsBefore).filter((id) => !stopsAfter[id]),
      routes_changed: [...engineers].filter((id) => (sequencesBefore.get(id) ?? '') !== (sequencesAfter.get(id) ?? '')),
    },
    before,
    after,
  )
}

export const SHIFT_THRESHOLD_MIN = 15

export interface Transfer {
  orderId: string
  from: string
  to: string
}

export interface Shift {
  orderId: string
  minutes: number
}

export interface PlanChanges {
  count: number
  transferred: Transfer[]
  shifted: Shift[]
  order: string[]
  removed: string[]
  added: string[]
}

export function planChanges(before: Plan, after: Plan): PlanChanges {
  const stopsBefore = stopsByOrder(before)
  const stopsAfter = stopsByOrder(after)
  const kept = (orderId: string) => Boolean(stopsBefore[orderId] && stopsAfter[orderId])
  const placeBefore = keptPositions(before, kept)
  const placeAfter = keptPositions(after, kept)
  const transferred: Transfer[] = []
  const shifted: Shift[] = []
  const order: string[] = []

  for (const [orderId, now] of Object.entries(stopsAfter)) {
    const was = stopsBefore[orderId]
    if (!was) {
      continue
    }
    const shift = Math.abs(minutes(now.stop.start) - minutes(was.stop.start))
    if (was.engineerId !== now.engineerId) {
      transferred.push({ orderId, from: was.engineerId, to: now.engineerId })
    } else if (shift >= SHIFT_THRESHOLD_MIN) {
      shifted.push({ orderId, minutes: shift })
    } else if (shift > 0 || placeBefore[orderId] !== placeAfter[orderId]) {
      order.push(orderId)
    }
  }
  const removed = Object.keys(stopsBefore).filter((id) => !stopsAfter[id])
  const added = Object.keys(stopsAfter).filter((id) => !stopsBefore[id])

  return { count: transferred.length + shifted.length + removed.length, transferred, shifted, order: order.sort(), removed, added }
}

function keptPositions(plan: Plan, kept: (orderId: string) => boolean): Record<string, number> {
  const positions: Record<string, number> = {}
  for (const route of plan.routes) {
    route.stops.filter((stop) => kept(stop.order_id)).forEach((stop, index) => {
      positions[stop.order_id] = index
    })
  }
  return positions
}
