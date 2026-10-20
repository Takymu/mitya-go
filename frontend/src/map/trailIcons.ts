import L from 'leaflet'

import { TRANSPORT_PATHS } from '../components/TransportIcon'
import type { TrailMarkerKind } from './trailStyle'

type ShownMarker = Exclude<TrailMarkerKind, 'none'>

const FOOTPRINT =
  '<path d="M4.2 1.2c1.2 0 2 1 2 2.2 0 .8-.3 1.4-.6 2.1-.3.8-.2 1.6-.2 2.2 0 .7-.4 1.2-1 1.2s-1-.5-1-1.2c0-.7-.4-1.4-.7-2.1-.3-.7-.5-1.3-.5-2.1 0-1.2.8-2.3 2-2.3z"/><path d="M8.8 3.6c1.1 0 1.8.9 1.8 2 0 .7-.3 1.3-.5 1.9-.3.7-.2 1.4-.2 2 0 .6-.4 1.1-.9 1.1s-.9-.5-.9-1.1c0-.6-.3-1.3-.6-2-.3-.6-.5-1.2-.5-1.9 0-1.1.7-2 1.8-2z"/>' // ds-allow-hardcode: SVG path coordinates followed by smooth-curve commands, not CSS durations.

const VEHICLE: Record<Exclude<ShownMarker, 'footprint'>, string> = {
  bike: TRANSPORT_PATHS.bike,
  car: TRANSPORT_PATHS.car,
  bus: TRANSPORT_PATHS.public,
}

const iconCache = new Map<string, L.DivIcon>()

export function trailMarkerIcon(marker: ShownMarker, bearing: number, color: string, active = false): L.DivIcon {
  const rotation = rotationFor(marker, bearing)
  const key = `${marker}|${Math.round(rotation / 5)}|${color}|${active}`
  const cached = iconCache.get(key)
  if (cached) {
    return cached
  }

  const glyph = marker === 'footprint'
    ? `<svg class="trail-trail" viewBox="0 0 12 12" aria-hidden="true"><g fill="currentColor">${FOOTPRINT}</g></svg>`
    : `<svg class="trail-vehicle" viewBox="0 0 24 24" aria-hidden="true"><path d="${VEHICLE[marker]}"/></svg>`
  const icon = L.divIcon({
    className: active ? 'trail-icon-wrap trail-icon-active' : 'trail-icon-wrap',
    html: `<span class="trail-icon trail-icon-${marker}" style="--c:${color};--turn:${rotation}deg">${glyph}</span>`,
    iconSize: [24, 24],
    iconAnchor: [12, 12],
  })
  iconCache.set(key, icon)
  return icon
}

function rotationFor(marker: ShownMarker, bearing: number): number {
  if (marker === 'footprint') {
    return bearing + 90
  }
  if (marker === 'bus') {
    return 0
  }

  return Math.cos((bearing * Math.PI) / 180) < 0 ? bearing + 180 : bearing
}
