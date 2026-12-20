import { Fragment, useEffect, useReducer, useState } from 'react'
import { CircleMarker, Marker, Polyline, Tooltip, useMap } from 'react-leaflet'

import { useMapColors } from '../colors'
import type { LatLon } from '../geo'
import { formatTime } from '../i18n/format'
import { useT } from '../i18n/I18nProvider'
import type { Translator } from '../i18n/i18n'
import type { Detour, PathsView } from '../kernel/types'
import type { Engineer } from '../types'
import { trailMarkerIcon } from './trailIcons'
import { parkingClearOfStops, parkingPlacement, trailLayerMarkers } from './trailLayer'
import type { parkingLayerVisits } from './trailLayer'
import { parkingDoorIcon, parkingIcon, parkingTriedIcon } from './parkingIcon'
import { isEstimatedDetour } from './trailPaths'
import { trailStyle } from './trailStyle'
import type { TripSegment } from './usePublicTrips'
import './trails.css'

interface TrailsLayerProps {
  paths: PathsView
  engineers: Record<string, Engineer>
  dimmed: (engineerId: string) => boolean
  opacityOf?: (engineerId: string) => number
  allLegs?: boolean
  selectedEngineer?: string | null
  onSelectEngineer?: (engineerId: string, point: LatLon) => void
  onHoverEngineer?: (engineerId: string | null) => void
  segments?: Record<string, TripSegment[]>
  parking?: ReturnType<typeof parkingLayerVisits>
}

export function TrailsLayer({ paths, engineers, dimmed, opacityOf: givenOpacity, allLegs = false, selectedEngineer, onSelectEngineer, onHoverEngineer, segments, parking = [] }: TrailsLayerProps) {
  const map = useMap()
  const colors = useMapColors()
  const t = useT()
  useZoomTick(map)
  const project = (point: LatLon): [number, number] => {
    const projected = map.latLngToContainerPoint(point)
    return [projected.x, projected.y]
  }
  const opacityOf = (engineerId: string) => (givenOpacity ? givenOpacity(engineerId) : dimmed(engineerId) ? 0.15 : 1)
  const markers = trailLayerMarkers({
    paths,
    transportOf: (engineerId) => engineers[engineerId]?.transport ?? 'car',
    opacityOf,
    project,
    inViewport: (point) => map.getBounds().contains(point),
    zoom: map.getZoom(),
    segments,
  })

  const stops = Object.values(paths.legs).flatMap((legs) => legs.flatMap((line) => line.length ? [line[line.length - 1]] : []))
  const parkingStops = [...stops, ...parking.flatMap((item) => item.door ? [item.door] : [])]
  const [parkingSize] = useState(() => {
    const style = getComputedStyle(document.documentElement)
    return { clearance: parseFloat(style.getPropertyValue('--parking-stop-clearance')), offset: parseFloat(style.getPropertyValue('--parking-door-offset')) }
  })
  const clearOfStops = (point: LatLon, offset: [number, number] = [0, 0]) => parkingClearOfStops(point, parkingStops, project, parkingSize.clearance, offset)
  const visibleParking = map.getZoom() >= 16 ? parking.flatMap((item) => {
    const placement = parkingPlacement(item, paths)
    return placement ? [placement] : []
  }) : []

  return (
    <>
      {visibleParking.map(({ visit, spot, tried, walk, actual, door }) => {
        const label = t(actual ? 'ui.map.parking.actual' : 'ui.map.parking.planned', { order: visit.order_id })
        const minutes = actual ? visit.actual! : visit
        const details = t(actual ? 'ui.map.parking.actualMinutes' : 'ui.map.parking.modelMinutes', { search: minutes.search_minutes, walk: minutes.walk_minutes })
        const estimate = !actual && visit.kind === 'street' ? t('ui.map.parking.estimatedStreet') : ''
        const title = [label, details, estimate].filter(Boolean).join('. ')
        const atDoor = actual && door?.[0] === spot.lat && door[1] === spot.lon
        const offset: [number, number] = atDoor ? [parkingSize.offset, -parkingSize.offset] : [0, 0]
        return (
          <Fragment key={`parking-${visit.engineer_id}-${visit.order_id}`}>
            {walk.length > 1 && <Polyline positions={walk} className="parking-walk" pathOptions={{ opacity: opacityOf(visit.engineer_id) }} interactive={false} />}
            {tried.filter((point) => clearOfStops([point.lat, point.lon])).map((point, index) => (
              <Marker key={index} position={[point.lat, point.lon]} icon={parkingTriedIcon} opacity={opacityOf(visit.engineer_id)} keyboard={false} interactive={false} zIndexOffset={-500} />
            ))}
            {clearOfStops([spot.lat, spot.lon], offset) && <Marker
              key={title}
              position={[spot.lat, spot.lon]}
              icon={atDoor ? parkingDoorIcon : parkingIcon}
              opacity={opacityOf(visit.engineer_id)}
              keyboard
              zIndexOffset={-100}
              bubblingMouseEvents={false}
              title={title}
              alt={title}
              eventHandlers={{ keydown: ({ originalEvent, target }) => {
                if (originalEvent.key === 'Escape') {
                  target.closeTooltip()
                }
              } }}
            >
              <Tooltip direction="top">
                <div>{label}</div>
                <div>{details}</div>
                {estimate && <div>{estimate}</div>}
              </Tooltip>
            </Marker>}
          </Fragment>
        )
      })}
      {Object.entries(paths.legs).map(([engineerId, legs]) => {
        if (segments?.[engineerId]) {
          return null
        }
        const engineer = engineers[engineerId]
        if (!engineer) {
          return null
        }
        const opacity = opacityOf(engineerId)
        const simulated = paths.estimated[engineerId] ?? []

        return legs.map((line, index) => {
          const estimated = simulated[index] === true
          if ((!allLegs && !estimated) || line.length < 2) {
            return null
          }
          const style = trailStyle({ transport: engineer.transport, travelled: allLegs, estimated })
          return (
            <Polyline
              key={`trail-${engineerId}-${index}`}
              positions={line}
              pathOptions={{
                color: colors.ink,
                weight: style.weight,
                dashArray: style.dashArray,
                opacity: opacity * style.opacity,
              }}
              interactive={false}
            />
          )
        })
      })}
      {markers.map((marker, index) => (
        <Marker
          key={`trail-mark-${marker.engineerId}-${index}`}
          position={marker.point}
          icon={trailMarkerIcon(marker.kind, marker.bearing, colors.ink, selectedEngineer === marker.engineerId)}
          opacity={marker.opacity}
          zIndexOffset={-200}
          keyboard={markers.findIndex((item) => item.engineerId === marker.engineerId) === index}
          title={t(`ui.map.trail.${engineers[marker.engineerId]?.transport ?? 'car'}`)}
          bubblingMouseEvents={false}
          eventHandlers={{
            mouseover: () => onHoverEngineer?.(marker.engineerId),
            mouseout: () => onHoverEngineer?.(null),
            click: () => onSelectEngineer?.(marker.engineerId, marker.point),
          }}
        >
          <Tooltip direction="top">{t(`ui.map.trail.${engineers[marker.engineerId]?.transport ?? 'car'}`)}</Tooltip>
        </Marker>
      ))}
      {Object.entries(paths.detours).map(([engineerId, detours]) => {
        const engineer = engineers[engineerId]
        if (!engineer) {
          return null
        }
        const opacity = opacityOf(engineerId)

        return detours.map((detour, index) => {
          const estimate = isEstimatedDetour(detour)
          const style = trailStyle({ transport: engineer.transport, travelled: true, estimated: estimate })
          return (
            <Fragment key={`detour-${engineerId}-${index}`}>
              {detour.line.length > 1 && (
                <Polyline
                  positions={detour.line}
                  pathOptions={{ color: colors.ink, weight: style.weight, dashArray: style.dashArray, opacity }}
                  interactive={false}
                />
              )}
              <CircleMarker
                center={[detour.point.lat, detour.point.lon]}
                radius={5}
                pathOptions={{ color: colors.warn, fillColor: colors.surface, fillOpacity: 1, weight: 2.5, opacity }}
              >
                <Tooltip direction="top" offset={[0, -6]}>{turnLabel(t, detour, estimate)}</Tooltip>
              </CircleMarker>
            </Fragment>
          )
        })
      })}
    </>
  )
}

function turnLabel(t: Translator, detour: Detour, estimate: boolean): string {
  const label = t('ui.map.travel.turn', { time: formatTime(Math.floor(detour.at_s / 60)) })
  return estimate ? t('ui.map.travel.estimated', { text: label }) : label
}

function useZoomTick(map: ReturnType<typeof useMap>): void {
  const [, tick] = useReducer((value: number) => value + 1, 0)

  useEffect(() => {
    map.on('zoomend moveend resize', tick)
    return () => {
      map.off('zoomend moveend resize', tick)
    }
  }, [map])
}
