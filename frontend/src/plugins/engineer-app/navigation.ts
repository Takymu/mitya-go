import { haversineKm, type LatLon } from '../../geo'
import type { EngineerView, Message, PathsView, PlanRef, Point } from '../../kernel/types'
import { parkingWalk, streetParkingWalk } from '../../map/trailPaths'
import type { ParkingVisit } from '../../map/useParking'
import type { TripAnswer, TripLeg } from '../../map/usePublicTrips'
import type { DayRow } from './engineer-day'

export interface NavigationSegment {
  mode: string
  path: LatLon[]
  estimated: boolean
  text?: Message
  distanceM?: number
}

export function navigationLeg(rows: DayRow[], current: number, engineer: EngineerView, paths: PathsView | null, parking: ParkingVisit | null, transit?: TripAnswer, plan?: PlanRef) {
  const row = rows[current]
  if (!row?.order?.point) {
    return null
  }
  const destination = row.order.point
  const origin = current > 0 ? rows[current - 1].order?.point ?? null : engineer.start
  const matches = !plan || (paths?.plan?.id === plan.id && paths.plan.version === plan.version)
  const line = matches ? paths?.legs[engineer.id]?.[current] ?? [] : []
  const estimated = paths?.estimated[engineer.id]?.[current] ?? true
  let segments: NavigationSegment[] = line.length > 1 ? [{ mode: engineer.mode, path: line, estimated }] : []
  if (engineer.mode === 'public') {
    const legs = transit?.trips[current]?.filter((leg) => leg.path.length > 1)
    if (legs?.length) {
      segments = legs.map((leg: TripLeg & { text?: Message }) => ({ mode: leg.mode === 'walk' ? 'foot' : 'public', path: leg.path, estimated: leg.estimated ?? false, text: leg.text }))
    }
  }
  let parkingPoint: LatLon | null = null
  if (engineer.mode === 'car' && parking) {
    const door: LatLon = [destination.lat, destination.lon]
    const walk = parking.kind === 'street' ? streetParkingWalk(line, door, parking.walk_m) : parkingWalk([parking.spot.lat, parking.spot.lon], door)
    parkingPoint = parking.kind === 'street' ? walk[0] ?? null : [parking.spot.lat, parking.spot.lon]
    if (walk.length > 1) {
      const road = parking.kind === 'street' ? [...line.slice(0, line.length - walk.length + 1), walk[0]] : roadToParking(line, walk[0])
      segments = road.length > 1 ? [{ mode: 'car', path: road, estimated: estimated || parking.kind !== 'street' }] : []
      segments.push({ mode: 'foot', path: walk, estimated: parking.kind !== 'street', distanceM: parking.walk_m })
    }
  }

  return { row, origin, destination, segments, parkingPoint, parking }
}

export function navigationStages(leg: NonNullable<ReturnType<typeof navigationLeg>>) {
  const stages = leg.segments.map((segment) => ({
    mode: segment.mode,
    duration: null as number | null,
    text: segment.text,
    distanceM: segment.distanceM ?? segment.path.slice(1).reduce((total, point, index) => total + haversineKm(segment.path[index], point) * 1000, 0),
  }))
  if (leg.parkingPoint && leg.parking) {
    const walk = stages.findIndex((stage) => stage.mode === 'foot')
    stages.splice(walk < 0 ? stages.length : walk, 0, { mode: 'parking', duration: leg.parking.search_minutes, text: undefined, distanceM: 0 })
    if (walk >= 0) {
      stages[walk + 1].duration = leg.parking.walk_minutes
    }
  }

  return stages
}

function roadToParking(line: LatLon[], parking: LatLon): LatLon[] {
  if (line.length < 2) {
    return []
  }
  let nearest = 0
  let distance = Number.POSITIVE_INFINITY
  line.forEach((point, index) => {
    const current = haversineKm(point, parking)
    if (current < distance) {
      nearest = index
      distance = current
    }
  })

  return [...line.slice(0, nearest + 1), parking]
}

export function navigatorUrl(destination: Point, mode: string, origin: Point | null): string {
  const type: Record<string, string> = { car: 'auto', public: 'mt', bike: 'bc', foot: 'pd' }
  const from = origin ? `${origin.lat},${origin.lon}` : ''

  return `https://yandex.ru/maps/?rtext=${from}~${destination.lat},${destination.lon}&rtt=${type[mode] ?? 'auto'}`
}
