import { requestId } from '../kernel/client'
import type { Event } from '../kernel/types'
import { makeRecord, stopsByOrder, type EventRecord } from '../derive'
import { tr } from '../i18n/i18n'
import { minutes } from '../time'
import type { Change, Diff, Plan, PlanEvent } from '../types'

export function kernelEvent(event: PlanEvent): Event {
  const at = minutes(event.time)
  const id = `ui.${requestId()}`

  if (event.type === 'urgent_order') {
    const order = event.order
    if (order.lat == null || order.lon == null || order.duration_min == null) {
      throw new Error(tr('ui.day.kernel.urgent-data'))
    }
    return {
      id,
      at,
      kind: 'emergency-dispatch.urgent-order',
      data: {
        order_id: order.id,
        lat: order.lat,
        lon: order.lon,
        address: order.address ?? '',
        district: order.district ?? '',
        skill: order.skill ?? 'emergency',
        window_start: minutes(order.window_start ?? event.time),
        window_end: minutes(order.window_end ?? '23:59'),
        duration_min: order.duration_min,
      },
    }
  }
  if (event.type === 'cancel_order') {
    return { id, at, kind: 'order-cancelled', data: { order_id: event.order_id } }
  }
  if (event.type === 'engineer_unavailable') {
    return { id, at, kind: 'engineer-unavailable', data: { engineer_id: event.engineer_id } }
  }
  if (event.type === 'engineer_delayed') {
    return { id, at, kind: 'engineer-delayed', data: { engineer_id: event.engineer_id, minutes: event.minutes } }
  }
  throw new Error(tr('ui.day.kernel.new-order-unavailable'))
}

export function kernelEventRecord(event: PlanEvent, before: Plan, after: Plan): EventRecord {
  const oldStops = stopsByOrder(before)
  const nextStops = stopsByOrder(after)
  const oldIds = new Set(Object.keys(oldStops))
  const nextIds = new Set(Object.keys(nextStops))
  const previouslyUnassigned = new Set(before.unassigned.map((item) => item.order_id))
  const changed: Change[] = Object.entries(nextStops).flatMap(([id, next]) => {
    const old = oldStops[id]
    if (!old || (old.engineerId === next.engineerId && old.position === next.position && old.stop.start === next.stop.start)) {
      return []
    }
    return [{
      order_id: id,
      from_engineer: old.engineerId,
      to_engineer: next.engineerId,
      from_seq: old.position,
      to_seq: next.position,
      from_start: old.stop.start,
      to_start: next.stop.start,
    }]
  })
  const newlyUnassigned = [...oldIds].filter((id) => !nextIds.has(id) && after.unassigned.some((item) => item.order_id === id))
  const removed = [...oldIds].filter((id) => !nextIds.has(id) && !newlyUnassigned.includes(id))
  const oldRoutes = new Map(before.routes.map((route) => [route.engineer_id, route.stops.map((stop) => stop.order_id).join(',')]))
  const nextRoutes = new Map(after.routes.map((route) => [route.engineer_id, route.stops.map((stop) => stop.order_id).join(',')]))
  const changedEngineers = new Set(changed.flatMap((change) => [change.from_engineer, change.to_engineer]))
  const diff: Diff = {
    event,
    before_plan_id: before.id,
    after_plan_id: after.id,
    changed,
    newly_assigned: [...nextIds].filter((id) => previouslyUnassigned.has(id)),
    newly_unassigned: newlyUnassigned,
    removed,
    added: [...nextIds].filter((id) => !oldIds.has(id) && !previouslyUnassigned.has(id)),
    routes_changed: [...new Set([...oldRoutes.keys(), ...nextRoutes.keys()])].filter((id) => oldRoutes.get(id) !== nextRoutes.get(id) || changedEngineers.has(id)),
    locked_stops: Object.values(nextStops).filter((ref) => ref.stop.locked).length,
    metrics_before: before.metrics,
    metrics_after: after.metrics,
    summary: '',
  }
  return makeRecord(event, diff, before, after)
}
