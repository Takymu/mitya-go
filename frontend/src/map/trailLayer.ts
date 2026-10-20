import type { LatLon } from '../geo'
import type { PathsView } from '../kernel/types'
import type { Transport } from '../types'
import { isEstimatedDetour } from './trailPaths'
import { trailMarkers, trailStyle, type TrailMarkerKind } from './trailStyle'
import type { TripSegment } from './usePublicTrips'
import { orderPoint } from '../geo'
import type { Order } from '../types'
import { parkingWalk } from './trailPaths'
import type { ParkingVisit } from './useParking'

export const TRAIL_MARKER_BUDGET = 600
const MARKERS_PER_LEG = 120

export function parkingLayerVisits(visits: ParkingVisit[], orders: Record<string, Order>, atS: number | null, reached?: Set<string>) {
  return visits.flatMap((visit) => {
    const actual = atS !== null
    if (actual && (!visit.actual || visit.arrive_at_s > atS || (reached && !reached.has(visit.order_id)))) {
      return []
    }
    const spot = actual ? visit.actual!.spot : visit.spot
    const tried = actual ? visit.actual!.tried.filter((point) => point.lat !== spot.lat || point.lon !== spot.lon) : []
    return [{ visit, spot, tried, walk: parkingWalk(visit, orderPoint(orders[visit.order_id]), actual), actual }]
  })
}

type ShownMarker = Exclude<TrailMarkerKind, 'none'>

export interface TrailMarkerPlacement {
  engineerId: string
  kind: ShownMarker
  point: LatLon
  bearing: number
  opacity: number
}

export interface TrailMarkerSource {
  engineerId: string
  kind: ShownMarker
  line: LatLon[]
  spacingPx: number
  opacity: number
}

export interface TrailMarkerInput {
  paths: PathsView
  transportOf: (engineerId: string) => Transport
  opacityOf: (engineerId: string) => number
  project: (point: LatLon) => [number, number]
  inViewport: (point: LatLon) => boolean
  zoom: number
  budget?: number
  segments?: Record<string, TripSegment[]>
}

export function trailLayerMarkers(input: TrailMarkerInput): TrailMarkerPlacement[] {
  const visible: TrailMarkerPlacement[] = []
  for (const source of trailSources(input)) {
    for (const marker of trailMarkers(source.line, input.project, source.spacingPx, MARKERS_PER_LEG, input.zoom)) {
      if (!input.inViewport(marker.point)) {
        continue
      }
      visible.push({
        engineerId: source.engineerId,
        kind: source.kind,
        point: marker.point,
        bearing: marker.bearing,
        opacity: source.opacity,
      })
    }
  }
  return limit(visible, input.budget ?? TRAIL_MARKER_BUDGET)
}

function trailSources(input: TrailMarkerInput): TrailMarkerSource[] {
  const sources: TrailMarkerSource[] = []
  for (const [engineerId, legs] of Object.entries(input.paths.legs)) {
    const detailed = input.segments?.[engineerId]
    if (detailed) {
      for (const segment of detailed) {
        const style = trailStyle({ transport: segment.mode, travelled: false, estimated: segment.estimated })
        if (style.marker !== 'none') {
          sources.push({ engineerId, kind: style.marker, line: segment.path, spacingPx: style.spacingPx, opacity: input.opacityOf(engineerId) })
        }
      }
      continue
    }
    const transport = input.transportOf(engineerId)
    const estimated = input.paths.estimated[engineerId] ?? []
    legs.forEach((line, index) => {
      const style = trailStyle({ transport, travelled: false, estimated: estimated[index] === true })
      if (style.marker !== 'none') {
        sources.push({
          engineerId,
          kind: style.marker,
          line,
          spacingPx: style.spacingPx,
          opacity: input.opacityOf(engineerId),
        })
      }
    })
  }
  for (const [engineerId, detours] of Object.entries(input.paths.detours)) {
    const transport = input.transportOf(engineerId)
    for (const detour of detours) {
      const style = trailStyle({ transport, travelled: true, estimated: isEstimatedDetour(detour) })
      if (style.marker !== 'none') {
        sources.push({
          engineerId,
          kind: style.marker,
          line: detour.line,
          spacingPx: style.spacingPx,
          opacity: input.opacityOf(engineerId),
        })
      }
    }
  }
  return sources
}

function limit(markers: TrailMarkerPlacement[], budget: number): TrailMarkerPlacement[] {
  if (budget < 1) {
    return []
  }
  if (markers.length <= budget) {
    return markers
  }
  return Array.from({ length: budget }, (_, index) => markers[Math.floor((index * markers.length) / budget)])
}
