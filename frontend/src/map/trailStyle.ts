import type { LatLon } from '../geo'
import type { Transport } from '../types'

export type TrailMarkerKind = 'footprint' | 'bike' | 'car' | 'bus' | 'none'

export interface TrailSegment {
  transport: Transport
  travelled: boolean
  estimated: boolean
}

export interface TrailStyle {
  weight: number
  dashArray: string | undefined
  opacity: number
  marker: TrailMarkerKind
  spacingPx: number
}

export interface TrailMarkerPoint {
  point: LatLon
  bearing: number
}

const ESTIMATED_DASH = '3 5'
const ESTIMATED_WEIGHT = 2
const ESTIMATED_OPACITY = 0.95
const TRAVELLED_EXTRA_WEIGHT = 0.5
const MIN_MARKER_PATH_PX = 18

const TRANSPORT_STYLES: Record<Transport, Omit<TrailStyle, 'opacity'>> = {
  foot: { weight: 2.5, dashArray: '1 6', marker: 'footprint', spacingPx: 80 },
  bike: { weight: 3, dashArray: '7 4', marker: 'bike', spacingPx: 100 },
  car: { weight: 4, dashArray: undefined, marker: 'car', spacingPx: 120 },
  public: { weight: 4, dashArray: '12 4 2 4', marker: 'bus', spacingPx: 120 },
}

const markerCache = new WeakMap<LatLon[], Map<string, TrailMarkerPoint[]>>()

export function trailStyle(segment: TrailSegment): TrailStyle {
  if (segment.estimated) {
    return {
      weight: ESTIMATED_WEIGHT,
      dashArray: ESTIMATED_DASH,
      opacity: ESTIMATED_OPACITY,
      marker: 'none',
      spacingPx: 0,
    }
  }

  const base = TRANSPORT_STYLES[segment.transport]
  return {
    ...base,
    weight: segment.travelled ? base.weight + TRAVELLED_EXTRA_WEIGHT : base.weight,
    opacity: segment.travelled ? 1 : 0.9,
  }
}

export function trailMarkers(
  path: LatLon[],
  project: (point: LatLon) => [number, number],
  spacingPx: number,
  maxMarkers: number,
  zoom?: number,
): TrailMarkerPoint[] {
  if (zoom === undefined) {
    return sampleTrail(path, project, spacingPx, maxMarkers)
  }

  const key = `${zoom}|${spacingPx}|${maxMarkers}`
  let byKey = markerCache.get(path)
  if (!byKey) {
    byKey = new Map()
    markerCache.set(path, byKey)
  }
  const cached = byKey.get(key)
  if (cached) {
    return cached
  }
  const sampled = sampleTrail(path, project, spacingPx, maxMarkers)
  byKey.set(key, sampled)
  return sampled
}

function sampleTrail(
  path: LatLon[],
  project: (point: LatLon) => [number, number],
  spacingPx: number,
  maxMarkers: number,
): TrailMarkerPoint[] {
  if (path.length < 2 || !(spacingPx > 0) || maxMarkers < 1) {
    return []
  }

  const projected = path.map(project)
  const lengths: number[] = []
  let total = 0
  for (let index = 1; index < projected.length; index += 1) {
    const length = pixelDistance(projected[index - 1], projected[index])
    lengths.push(length)
    total += length
  }
  if (total < MIN_MARKER_PATH_PX) {
    return []
  }

  const step = Math.max(spacingPx, total / maxMarkers)
  const count = Math.floor(total / step)
  const distances = Array.from({ length: count }, (_, index) => step * (index + 0.5))
  return pointsAlong(path, projected, lengths, distances)
}

function pointsAlong(
  path: LatLon[],
  projected: [number, number][],
  lengths: number[],
  distances: number[],
): TrailMarkerPoint[] {
  const markers: TrailMarkerPoint[] = []
  let segment = 0
  let walked = 0

  for (const distance of distances) {
    while (segment < lengths.length && walked + lengths[segment] < distance) {
      walked += lengths[segment]
      segment += 1
    }
    if (segment >= lengths.length) {
      const last = lengths.length
      markers.push({ point: path[last], bearing: bearingDegrees(projected[last - 1], projected[last]) })
      continue
    }
    const length = lengths[segment]
    const share = length > 0 ? (distance - walked) / length : 0
    markers.push({
      point: lerpLatLon(path[segment], path[segment + 1], share),
      bearing: bearingDegrees(projected[segment], projected[segment + 1]),
    })
  }

  return markers
}

function lerpLatLon(from: LatLon, to: LatLon, share: number): LatLon {
  return [from[0] + (to[0] - from[0]) * share, from[1] + (to[1] - from[1]) * share]
}

function pixelDistance(from: [number, number], to: [number, number]): number {
  return Math.hypot(to[0] - from[0], to[1] - from[1])
}

function bearingDegrees(from: [number, number], to: [number, number]): number {
  return (Math.atan2(to[1] - from[1], to[0] - from[0]) * 180) / Math.PI
}
