import { Fragment, useEffect, useReducer } from 'react'
import { CircleMarker, Marker, Polyline, Tooltip, useMap } from 'react-leaflet'

import { useMapColors } from '../colors'
import type { LatLon } from '../geo'
import { formatTime } from '../i18n/format'
import { useT } from '../i18n/I18nProvider'
import type { Translator } from '../i18n/i18n'
import type { Detour, PathsView } from '../kernel/types'
import type { Engineer } from '../types'
import { trailMarkerIcon } from './trailIcons'
import { trailLayerMarkers } from './trailLayer'
import type { parkingLayerVisits } from './trailLayer'
import { parkingIcon, parkingTriedIcon } from './parkingIcon'
import { isEstimatedDetour } from './trailPaths'
import { trailStyle } from './trailStyle'
import type { TripSegment } from './usePublicTrips'
import './trails.css'

interface TrailsLayerProps {
  paths: PathsView
  engineers: Record<string, Engineer>
  dimmed: (engineerId: string) => boolean
  allLegs?: boolean
  selectedEngineer?: string | null
  onSelectEngineer?: (engineerId: string, point: LatLon) => void
  segments?: Record<string, TripSegment[]>
  parking?: ReturnType<typeof parkingLayerVisits>
}

export function TrailsLayer({ paths, engineers, dimmed, allLegs = false, selectedEngineer, onSelectEngineer, segments, parking = [] }: TrailsLayerProps) {
  const map = useMap()
  const colors = useMapColors()
  const t = useT()
  useZoomTick(map)
  const project = (point: LatLon): [number, number] => {
    const projected = map.latLngToContainerPoint(point)
    return [projected.x, projected.y]
  }
  const opacityOf = (engineerId: string) => (dimmed(engineerId) ? 0.15 : 1)
  const markers = trailLayerMarkers({
    paths,
    transportOf: (engineerId) => engineers[engineerId]?.transport ?? 'car',
    opacityOf,
    project,
    inViewport: (point) => map.getBounds().contains(point),
    zoom: map.getZoom(),
    segments,
  })

  return (
    <>
      {parking.map(({ visit, spot, tried, walk, actual }) => (
        <Fragment key={`parking-${visit.engineer_id}-${visit.order_id}`}>
          {walk.length > 1 && <Polyline positions={walk} className="parking-walk" pathOptions={{ opacity: opacityOf(visit.engineer_id) }} interactive={false} />}
          {tried.map((point, index) => (
            <Marker key={index} position={[point.lat, point.lon]} icon={parkingTriedIcon} opacity={opacityOf(visit.engineer_id)} keyboard={false} interactive={false} />
          ))}
          <Marker
            position={[spot.lat, spot.lon]}
            icon={parkingIcon}
            opacity={opacityOf(visit.engineer_id)}
            keyboard={false}
            interactive={false}
            title={t(actual ? 'ui.map.parking.actual' : 'ui.map.parking.planned', { order: visit.order_id })}
          >
            <Tooltip direction="top">{t(actual ? 'ui.map.parking.actual' : 'ui.map.parking.planned', { order: visit.order_id })}</Tooltip>
          </Marker>
        </Fragment>
      ))}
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
          const estimated = !allLegs && simulated[index] === true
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
          eventHandlers={{ click: () => onSelectEngineer?.(marker.engineerId, marker.point) }}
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
