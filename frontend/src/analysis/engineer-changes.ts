import type { Plan, Scenario, Stop } from '../types'

export type OrderChange = {
  id: string
  kind: 'lost' | 'gained' | 'shifted'
  before: { engineer: string; stop: Stop } | null
  after: { engineer: string; stop: Stop } | null
  beforePresent: boolean
  afterPresent: boolean
}

export type EngineerChange = {
  id: string
  name: string
  changes: OrderChange[]
  minutesDelta: number
  kmDelta: number
}

function visits(plan: Plan) {
  const result = new Map<string, { engineer: string; stop: Stop }>()
  for (const route of plan.routes) {
    for (const stop of route.stops) {
      result.set(stop.order_id, { engineer: route.engineer_id, stop })
    }
  }
  return result
}

export function engineerChanges(before: Plan, after: Plan, scenario: Scenario): EngineerChange[] {
  const oldVisits = visits(before)
  const newVisits = visits(after)
  const oldIds = new Set([...oldVisits.keys(), ...before.unassigned.map((item) => item.order_id)])
  const newIds = new Set([...newVisits.keys(), ...after.unassigned.map((item) => item.order_id)])
  const ids = new Set([...oldIds, ...newIds])
  const changes = new Map<string, OrderChange[]>()
  const add = (engineer: string, change: OrderChange) => {
    const list = changes.get(engineer) ?? []
    list.push(change)
    changes.set(engineer, list)
  }

  for (const id of ids) {
    const was = oldVisits.get(id) ?? null
    const now = newVisits.get(id) ?? null
    const change = { id, before: was, after: now, beforePresent: oldIds.has(id), afterPresent: newIds.has(id) }
    if (was?.engineer !== now?.engineer) {
      if (was) add(was.engineer, { ...change, kind: 'lost' })
      if (now) add(now.engineer, { ...change, kind: 'gained' })
    } else if (was && now && (was.stop.start !== now.stop.start || was.stop.seq !== now.stop.seq)) {
      add(was.engineer, { ...change, kind: 'shifted' })
    }
  }

  const names = new Map(scenario.engineers.map((engineer) => [engineer.id, engineer.name]))
  const oldRoutes = new Map(before.routes.map((route) => [route.engineer_id, route]))
  const newRoutes = new Map(after.routes.map((route) => [route.engineer_id, route]))
  const engineers = new Set([...names.keys(), ...oldRoutes.keys(), ...newRoutes.keys()])
  return [...engineers].map((id) => {
    const oldRoute = oldRoutes.get(id)
    const newRoute = newRoutes.get(id)
    return {
      id,
      name: names.get(id) ?? id,
      changes: changes.get(id) ?? [],
      minutesDelta: (newRoute?.travel_min ?? 0) + (newRoute?.work_min ?? 0) + (newRoute?.wait_min ?? 0) - (oldRoute?.travel_min ?? 0) - (oldRoute?.work_min ?? 0) - (oldRoute?.wait_min ?? 0),
      kmDelta: (after.metrics.distance_by_engineer[id] ?? newRoute?.distance_km ?? 0) - (before.metrics.distance_by_engineer[id] ?? oldRoute?.distance_km ?? 0),
    }
  }).sort((a, b) => b.changes.length - a.changes.length || Math.abs(b.minutesDelta) - Math.abs(a.minutesDelta) || Math.abs(b.kmDelta) - Math.abs(a.kmDelta) || a.name.localeCompare(b.name))
}
