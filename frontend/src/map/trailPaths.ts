import { orderPoint, startPoint, type LatLon } from '../geo'
import type { Detour, PathsView } from '../kernel/types'
import { minutes } from '../time'
import type { Engineer, Order, Plan, PlanGeometry, Scenario } from '../types'
import type { ParkingVisit } from './useParking'

const ROAD_SOURCE = 'road'
const STRAIGHT_POINTS = 2

export interface TrailDetour extends Detour {
  estimated: boolean
}

export function parkingWalk(visit: ParkingVisit, door: LatLon | null, actual = false): LatLon[] {
  if (!door) {
    return []
  }
  const spot = actual ? visit.actual?.spot : visit.spot
  if (!spot || (spot.lat === door[0] && spot.lon === door[1])) {
    return []
  }
  return [[spot.lat, spot.lon], door]
}

export function isEstimatedDetour(detour: Detour): boolean {
  const known = (detour as Partial<TrailDetour>).estimated
  if (known !== undefined) {
    return known
  }
  return detour.line.length <= STRAIGHT_POINTS
}

export function pathsFromPlan(
  plan: Plan,
  scenario: Scenario,
  orders: Record<string, Order>,
  geometry: PlanGeometry | null = null,
): PathsView {
  const engineers = new Map(scenario.engineers.map((engineer) => [engineer.id, engineer]))
  const legs: PathsView['legs'] = {}
  const estimated: PathsView['estimated'] = {}
  const detours: PathsView['detours'] = {}

  for (const route of plan.routes) {
    const engineer = engineers.get(route.engineer_id)
    if (!engineer) {
      continue
    }
    const made = routeLegs(engineer, route, scenario, orders, geometry)
    legs[route.engineer_id] = made.lines
    estimated[route.engineer_id] = made.flags
    const turned = detourLines(route.travel_history ?? [])
    if (turned.length) {
      detours[route.engineer_id] = turned
    }
  }

  return { plan: { id: plan.id, version: 0 }, legs, detours, estimated }
}

function routeLegs(
  engineer: Engineer,
  route: Plan['routes'][number],
  scenario: Scenario,
  orders: Record<string, Order>,
  geometry: PlanGeometry | null,
): { lines: LatLon[][]; flags: boolean[] } {
  const lines: LatLon[][] = []
  const flags: boolean[] = []
  const drawn = geometry?.legs[engineer.id]
  const road = drawn && drawn.length === route.stops.length && drawn.every((line) => line.length >= 1) ? drawn : null
  let previous = startPoint(engineer, scenario)

  route.stops.forEach((stop, index) => {
    const point = orderPoint(orders[stop.order_id]) ?? previous
    const origin: LatLon | null = stop.travel_origin?.lat != null && stop.travel_origin.lon != null
      ? [stop.travel_origin.lat, stop.travel_origin.lon]
      : previous
    const fallback: LatLon[] = stop.travel_path?.length
      ? stop.travel_path
      : origin && point
        ? [origin, point]
        : point
          ? [point]
          : []
    const line = road ? road[index] : fallback
    lines.push(line)
    flags.push(road ? line.length <= STRAIGHT_POINTS : !isRoad(stop))
    previous = point
  })

  return { lines, flags }
}

function isRoad(stop: Plan['routes'][number]['stops'][number]): boolean {
  if (stop.path_source !== undefined) {
    return stop.path_source === ROAD_SOURCE
  }
  return (stop.travel_path?.length ?? 0) > STRAIGHT_POINTS
}

function detourLines(traces: NonNullable<Plan['routes'][number]['travel_history']>): TrailDetour[] {
  const found: TrailDetour[] = []
  for (const trace of traces) {
    const end = trace.path[trace.path.length - 1]
    if (!end) {
      continue
    }
    found.push({
      at_s: Math.round(minutes(trace.finished_at) * 60),
      point: { lat: end[0], lon: end[1], address: '' },
      line: trace.path,
      estimated: trace.source !== ROAD_SOURCE,
    })
  }
  return found
}
