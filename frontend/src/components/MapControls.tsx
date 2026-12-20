import { useEffect, useReducer, useRef, useState, type ReactNode, type RefObject } from 'react'
import L from 'leaflet'

import type { ColorMode } from '../colors'
import type { LatLon } from '../geo'
import { useT } from '../i18n/I18nProvider'
import { goToPoint } from '../map-focus'
import { scaleBar } from '../map-scale'
import { ZONE_TOOL } from '../plugins/reachability/reachability'
import type { Workspace } from '../shell/editor-context'
import { useSlotContext } from '../slots/Slot'
import { SELECT_TOOL, setActiveTool, useActiveTool, useTools } from '../tools/registry'
import { PLACE_GLYPH } from './mapIcons'
import '../map-controls.css'

const COLOR_MODES: ColorMode[] = ['engineer', 'office', 'transport']
const SCALE_PX = 80
const FIT_PADDING: L.PointTuple = [28, 28]
const ROUTE_TRAILS_KEY = 'map:route-trails:'

const ICON = {
  plus: 'M9 3.5v11M3.5 9h11',
  minus: 'M3.5 9h11',
  frame: 'M2.5 6V2.5H6M12 2.5h3.5V6M15.5 12v3.5H12M6 15.5H2.5V12M5.6 7.6a1 1 0 1 0 2 0a1 1 0 1 0-2 0M10.4 6.6a1 1 0 1 0 2 0a1 1 0 1 0-2 0M8.4 11.2a1 1 0 1 0 2 0a1 1 0 1 0-2 0',
  layers: 'M9 2.5 2.5 6 9 9.5 15.5 6 9 2.5zM2.5 9.5 9 13l6.5-3.5M2.5 12.5 9 16l6.5-3.5',
}

interface MapControlsProps {
  map: L.Map
  bounds: L.LatLngBounds | null
  office: LatLon | null
  colorMode: ColorMode
  onColorMode: (mode: ColorMode) => void
  routesVisible: boolean
  onRoutesVisible: (visible: boolean) => void
  children?: ReactNode
}

function readRouteTrails(workspace: Workspace): boolean {
  try {
    return localStorage.getItem(ROUTE_TRAILS_KEY + workspace) !== 'false'
  } catch {
    return true
  }
}

export function useRouteTrails(workspace: Workspace) {
  const [visibleByWorkspace, setVisibleByWorkspace] = useState<Record<Workspace, boolean>>(() => ({
    planning: readRouteTrails('planning'),
    day: readRouteTrails('day'),
    analysis: readRouteTrails('analysis'),
  }))
  const setVisible = (visible: boolean) => {
    setVisibleByWorkspace((current) => ({ ...current, [workspace]: visible }))
    try {
      localStorage.setItem(ROUTE_TRAILS_KEY + workspace, String(visible))
    } catch {
      return
    }
  }
  return [visibleByWorkspace[workspace], setVisible] as const
}

export function MapControls({ map, bounds, office, colorMode, onColorMode, routesVisible, onRoutesVisible, children }: MapControlsProps) {
  const t = useT()
  useMapTick(map)
  const zoom = map.getZoom()

  return (
    <>
      <div className="mp-controls" role="group" aria-label={t('ui.map.controls')}>
        <div className="mp-group mp-view">
          <LayerMenu mode={colorMode} onMode={onColorMode} routesVisible={routesVisible} onRoutesVisible={onRoutesVisible}>
            {children}
          </LayerMenu>
          <MapButton label={t('ui.map.showAll')} disabled={!bounds} onClick={() => bounds && map.fitBounds(bounds, { padding: FIT_PADDING })}>
            <MapIcon path={ICON.frame} />
          </MapButton>
          {office && (
            <MapButton label={t('ui.map.office')} onClick={() => goToPoint(map, office)}>
              <span className="mp-glyph" dangerouslySetInnerHTML={{ __html: PLACE_GLYPH.office }} />
            </MapButton>
          )}
        </div>
        <div className="mp-group mp-zoom">
          <MapButton label={t('ui.map.zoomIn')} disabled={zoom >= map.getMaxZoom()} onClick={() => map.zoomIn()}>
            <MapIcon path={ICON.plus} />
          </MapButton>
          <MapButton label={t('ui.map.zoomOut')} disabled={zoom <= map.getMinZoom()} onClick={() => map.zoomOut()}>
            <MapIcon path={ICON.minus} />
          </MapButton>
        </div>
      </div>
      <ScaleBar map={map} />
    </>
  )
}

function useMapTick(map: L.Map): void {
  const [, tick] = useReducer((n: number) => n + 1, 0)

  useEffect(() => {
    map.on('zoomend moveend resize', tick)
    return () => {
      map.off('zoomend moveend resize', tick)
    }
  }, [map])
}

interface MapButtonProps {
  label: string
  onClick: () => void
  disabled?: boolean
  expanded?: boolean
  children: ReactNode
}

function MapButton({ label, onClick, disabled, expanded, children }: MapButtonProps) {
  return (
    <button type="button" className="mp-btn" title={label} aria-label={label} aria-expanded={expanded} aria-disabled={disabled || undefined} onClick={disabled ? undefined : onClick}>
      {children}
    </button>
  )
}

function MapIcon({ path }: { path: string }) {
  return (
    <svg className="mp-icon" viewBox="0 0 18 18" aria-hidden="true">
      <path d={path} />
    </svg>
  )
}

interface LayerMenuProps {
  mode: ColorMode
  onMode: (mode: ColorMode) => void
  routesVisible: boolean
  onRoutesVisible: (visible: boolean) => void
  children?: ReactNode
}

function LayerMenu({ mode, onMode, routesVisible, onRoutesVisible, children }: LayerMenuProps) {
  const t = useT()
  const { props } = useSlotContext()
  const zoneTool = useTools(props.workspace).find((tool) => tool.id === ZONE_TOOL)
  const activeTool = useActiveTool()
  const [open, setOpen] = useState(false)
  const box = useRef<HTMLDivElement>(null)
  useDismiss(open, box, () => setOpen(false))

  return (
    <div className="mp-layers" ref={box}>
      <MapButton label={t('ui.map.layers')} expanded={open} onClick={() => setOpen(!open)}>
        <MapIcon path={ICON.layers} />
      </MapButton>
      {open && (
        <div className="mp-layer-menu" role="group" aria-label={t('ui.map.layers')}>
          <label className="mp-layer-toggle">
            <input type="checkbox" checked={routesVisible} onChange={(event) => onRoutesVisible(event.target.checked)} />
            {t('ui.map.trail.title')}
          </label>
          {zoneTool && (
            <label className="mp-layer-toggle">
              <input type="checkbox" checked={activeTool?.id === ZONE_TOOL} onChange={(event) => setActiveTool(event.target.checked ? ZONE_TOOL : SELECT_TOOL)} />
              {zoneTool.title}
            </label>
          )}
          <span className="mp-menu-title">{t('ui.map.colorMode')}</span>
          <div className="seg" role="group" aria-label={t('ui.map.colorMode')}>
            {COLOR_MODES.map((option) => (
              <button key={option} type="button" className={option === mode ? 'on' : ''} aria-pressed={option === mode} onClick={() => onMode(option)}>
                {t(`ui.map.colorMode.${option}`)}
              </button>
            ))}
          </div>
          {children}
        </div>
      )}
    </div>
  )
}

function useDismiss(open: boolean, box: RefObject<HTMLElement>, close: () => void): void {
  const latest = useRef(close)
  latest.current = close

  useEffect(() => {
    if (!open) {
      return
    }
    const onPointer = (event: PointerEvent) => {
      if (!box.current?.contains(event.target as Node)) {
        latest.current()
      }
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.code === 'Escape') {
        event.stopPropagation()
        latest.current()
        box.current?.querySelector('button')?.focus()
      }
    }
    document.addEventListener('pointerdown', onPointer)
    window.addEventListener('keydown', onKey, true)
    return () => {
      document.removeEventListener('pointerdown', onPointer)
      window.removeEventListener('keydown', onKey, true)
    }
  }, [open, box])
}

function ScaleBar({ map }: { map: L.Map }) {
  const y = map.getSize().y / 2
  const across = map.distance(map.containerPointToLatLng([0, y]), map.containerPointToLatLng([SCALE_PX, y]))
  const { px, label } = scaleBar(across, SCALE_PX)
  if (!px) {
    return null
  }

  return (
    <div className="mp-scale">
      <span>{label}</span>
      <i style={{ width: px }} />
    </div>
  )
}
