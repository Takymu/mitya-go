import { haversineKm, orderPoint, startPoint, type LatLon, type RoadLegLookup } from '../geo'
import type { Detour, PathsView } from '../kernel/types'
import { minutes } from '../time'
import type { Engineer, Order, Plan, PlanGeometry, Scenario } from '../types'

const ROAD_SOURCE = 'road'
const STRAIGHT_POINTS = 2

export interface TrailDetour extends Detour {
  estimated: boolean
}

export function routeShapeSegments(engineerId: string, orderIds: string[], straight: LatLon[], geometry: PlanGeometry | null, roadLegs?: RoadLegLookup | null): { path: LatLon[]; estimated: boolean }[] {
  if (roadLegs) {
    return orderIds.flatMap((_, index) => {
      const path = roadLegs(engineerId, orderIds, index)
      return path === undefined ? [] : [{ path: path ?? straight.slice(index, index + 2), estimated: path === null }]
    })
  }
  if (!geometry) {
    return []
  }
  const legs = geometry.legs?.[engineerId]
  if (legs) {
    return legs.flatMap((line, index) => {
      const estimated = geometry.estimated?.[engineerId]?.[index] ?? line.length <= STRAIGHT_POINTS
      const path = line.length > 1 ? line : estimated ? straight.slice(index, index + 2) : line
      return path.length > 1 ? [{ path, estimated }] : []
    })
  }
  const path = geometry.routes[engineerId]
  if (path?.length) {
    return [{ path, estimated: !geometry.available || path.length <= STRAIGHT_POINTS }]
  }
  return geometry.source === 'kernel' || geometry.loading ? [] : [{ path: straight, estimated: true }]
}

export function parkingWalk(spot: LatLon, door: LatLon | null): LatLon[] {
  if (!door || (spot[0] === door[0] && spot[1] === door[1])) {
    return []
  }
  return [spot, door]
}

export function streetParkingWalk(line: LatLon[], door: LatLon | null, walkM: number): LatLon[] {
  return streetParkingPaths(line, door, walkM).walk
}

export function streetParkingPaths(line: LatLon[], door: LatLon | null, walkM: number): { road: LatLon[]; walk: LatLon[] } {
  const end = line[line.length - 1]
  if (!door || !end || !(walkM > 0) || haversineKm(end, door) > 0.03) {
    return { road: line, walk: [] }
  }
  const path = [...line]
  if (end[0] !== door[0] || end[1] !== door[1]) {
    path.push(door)
  }
  let remaining = walkM
  for (let index = path.length - 1; index > 0; index -= 1) {
    const from = path[index - 1]
    const to = path[index]
    const length = haversineKm(from, to) * 1000
    if (length > 0 && remaining <= length) {
      const fraction = 1 - remaining / length
      const spot: LatLon = [from[0] + (to[0] - from[0]) * fraction, from[1] + (to[1] - from[1]) * fraction]
      return { road: [...path.slice(0, index), spot], walk: [spot, ...path.slice(index)] }
    }
    remaining -= length
  }
  return { road: line, walk: [] }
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
  if (geometry && (geometry.loading || geometry.source === 'kernel') && !drawn) {
    return { lines, flags }
  }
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
    flags.push(road ? geometry?.estimated?.[engineer.id]?.[index] ?? line.length <= STRAIGHT_POINTS : !isRoad(stop))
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
