import { Fragment, useEffect, useLayoutEffect, useMemo, useRef, useState, type ReactNode } from 'react'
import { createPortal } from 'react-dom'
import L from 'leaflet'
import { Check, Trash2, X } from 'lucide-react'
import { Marker, Pane, Polyline, Tooltip, useMap, useMapEvents } from 'react-leaflet'

import { formatNumber } from '../i18n/format'
import { useT } from '../i18n/I18nProvider'
import type { Translator } from '../i18n/i18n'
import { SELECT_TOOL, setActiveTool, useActiveTool, type MapPoint } from './registry'
import { cancelRuler, finishRuler, moveRulerPoint, removeRuler, rulerKm, settleRuler, undoRulerPoint, useRuler, type RulerMeasurement } from './ruler-store'
import './ruler.css'

const vertexIcon = L.divIcon({ className: 'rl-vertex', iconSize: undefined })

export function formatRulerDistance(km: number, t: Translator): string {
  if (km < 1) {
    return t('ui.map.ruler.meters', { value: formatNumber(km * 1000) })
  }
  return t('ui.map.ruler.kilometers', { value: formatNumber(km, km > 10 ? 1 : 2) })
}

export function RulerLayer() {
  const { measurements, draft } = useRuler()
  const active = useActiveTool()?.id === 'ruler'
  const [cursor, setCursor] = useState<MapPoint | null>(null)

  useMapEvents({
    mousemove: (event) => {
      if (active && draft) {
        setCursor({ lat: event.latlng.lat, lon: event.latlng.lng })
      }
    },
    mouseout: () => setCursor(null),
  })

  useEffect(() => {
    if (!active) {
      settleRuler()
      setCursor(null)
    }
  }, [active])

  useEffect(() => setCursor(null), [draft?.id])

  useEffect(() => {
    if (!active) {
      return
    }
    const keydown = (event: KeyboardEvent) => {
      const target = event.target
      if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey || (target instanceof HTMLElement && target.closest('input, textarea, select, [contenteditable="true"]'))) {
        return
      }
      if (event.key === 'Enter') {
        if (target instanceof HTMLElement && target.closest('button, a, [role="button"]')) {
          return
        }
        event.preventDefault()
        finishRuler()
        setCursor(null)
      } else if (event.key === 'Backspace') {
        event.preventDefault()
        undoRulerPoint()
      } else if (event.key === 'Escape') {
        event.preventDefault()
        settleRuler()
        setActiveTool(SELECT_TOOL)
      }
    }
    window.addEventListener('keydown', keydown)
    return () => window.removeEventListener('keydown', keydown)
  }, [active])

  const last = draft?.points.at(-1)

  return (
    <Pane name="ruler" style={{ zIndex: 'var(--z-map)' }}>
      {measurements.map((measurement) => <Measurement key={measurement.id} measurement={measurement} drafting={false} />)}
      {draft && <Measurement measurement={draft} drafting />}
      {active && last && cursor && (
        <Polyline positions={[latLon(last), latLon(cursor)]} className="rl-line rl-preview" interactive={false} />
      )}
    </Pane>
  )
}

function Measurement({ measurement, drafting }: { measurement: RulerMeasurement; drafting: boolean }) {
  const t = useT()
  const { id, points, closed } = measurement
  const path = closed ? [...points, points[0]] : points
  const last = points.at(-1)
  const distance = formatRulerDistance(rulerKm(path), t)

  return (
    <>
      {path.slice(1).map((point, index) => (
        <Fragment key={`leg-${index}`}>
          <Polyline positions={[latLon(path[index]), latLon(point)]} className="rl-line" interactive={false} />
          <Polyline positions={[latLon(path[index]), latLon(point)]} className="rl-hit" bubblingMouseEvents={false}>
            <Tooltip sticky className="rl-distance">{formatRulerDistance(rulerKm([path[index], point]), t)}</Tooltip>
          </Polyline>
        </Fragment>
      ))}
      {points.map((point, index) => (
        <RulerVertex
          key={index}
          point={point}
          id={id}
          index={index}
          title={drafting && index === 0 && points.length >= 2 ? t('ui.map.ruler.close') : t('ui.map.ruler.vertex', { index: index + 1 })}
          onClick={() => {
            if (drafting && index === 0 && points.length >= 2) {
              finishRuler(true)
            }
          }}
        />
      ))}
      {last && (
        <RulerLabel point={last}>
          <div className="rl-readout" role="group" aria-label={t('ui.map.ruler.total', { distance })} onClick={(event) => event.stopPropagation()}>
            <output className="rl-total">{distance}</output>
            {drafting && (
              <>
                <button type="button" className="rl-action rl-finish" aria-label={t('ui.map.ruler.finish')} title={t('ui.map.ruler.finish')} disabled={points.length < 2} onClick={() => finishRuler()}>
                  <Check aria-hidden="true" />
                </button>
                <button type="button" className="rl-action" aria-label={t('ui.map.ruler.cancel')} title={t('ui.map.ruler.cancel')} onClick={() => { cancelRuler(); setActiveTool(SELECT_TOOL) }}>
                  <X aria-hidden="true" />
                </button>
              </>
            )}
            <button type="button" className="rl-action rl-delete" aria-label={t('ui.map.ruler.delete')} title={t('ui.map.ruler.delete')} onClick={() => removeRuler(id)}>
              <Trash2 aria-hidden="true" />
            </button>
          </div>
        </RulerLabel>
      )}
    </>
  )
}

function RulerVertex({ point, id, index, title, onClick }: { point: MapPoint; id: number; index: number; title: string; onClick: () => void }) {
  const marker = useRef<L.Marker>(null)
  const map = useMap()

  useEffect(() => {
    const element = marker.current?.getElement()
    if (!element) {
      return
    }
    const keydown = (event: KeyboardEvent) => {
      const directions: Record<string, [number, number]> = { ArrowLeft: [-1, 0], ArrowRight: [1, 0], ArrowUp: [0, -1], ArrowDown: [0, 1] }
      const direction = directions[event.key]
      const vertex = marker.current
      if (!direction || !vertex) {
        return
      }
      event.preventDefault()
      event.stopPropagation()
      const step = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--space-3'))
      const position = map.project(vertex.getLatLng()).add(L.point(direction[0] * step, direction[1] * step))
      const next = map.unproject(position)
      moveRulerPoint(id, index, { lat: next.lat, lon: next.lng })
    }
    element.addEventListener('keydown', keydown)
    return () => element.removeEventListener('keydown', keydown)
  }, [id, index, map])

  return (
    <Marker ref={marker} position={latLon(point)} icon={vertexIcon} draggable bubblingMouseEvents={false} title={title} eventHandlers={{
      click: onClick,
      drag: (event) => {
        const position = (event.target as L.Marker).getLatLng()
        moveRulerPoint(id, index, { lat: position.lat, lon: position.lng })
      },
    }} />
  )
}

function RulerLabel({ point, children }: { point: MapPoint; children: ReactNode }) {
  const [container] = useState(() => document.createElement('div'))
  const icon = useMemo(() => L.divIcon({ html: container, className: 'rl-label', iconSize: undefined }), [container])
  const map = useMapEvents({ move: placeLabel, resize: placeLabel, zoomend: placeLabel })

  function placeLabel() {
    const position = map.latLngToContainerPoint(latLon(point))
    const size = map.getSize()
    const bounds = container.getBoundingClientRect()
    const gap = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--space-5')) || 0
    container.classList.toggle('rl-label-left', position.x + bounds.width + gap > size.x)
    container.classList.toggle('rl-label-above', position.y + bounds.height > size.y)
  }

  useLayoutEffect(placeLabel)

  useEffect(() => {
    container.classList.add('rl-label-content')
    L.DomEvent.disableClickPropagation(container)
    L.DomEvent.disableScrollPropagation(container)
  }, [container])

  return (
    <>
      <Marker position={latLon(point)} icon={icon} keyboard={false} bubblingMouseEvents={false} />
      {createPortal(children, container)}
    </>
  )
}

function latLon(point: MapPoint): [number, number] {
  return [point.lat, point.lon]
}
