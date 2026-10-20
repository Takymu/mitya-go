import { Fragment, memo, useEffect, useMemo, useRef, useState, type CSSProperties } from 'react'
import {
  AttributionControl,
  CircleMarker,
  MapContainer,
  Marker,
  Polyline,
  Popup,
  TileLayer,
  Tooltip,
  useMap,
  useMapEvents,
} from 'react-leaflet'
import L from 'leaflet'
import 'leaflet/dist/leaflet.css'

import { useEngineerColor, useMapColors, type ColorMode } from '../colors'
import { displayAddress, ordersById } from '../derive'
import { orderPoint, routePieces, startPlaces, straightPath, type LatLon, type RoadLegLookup } from '../geo'
import { formatDuration, formatKm } from '../i18n/format'
import { useT } from '../i18n/I18nProvider'
import type { EngineerState } from '../sim'
import { useEditor } from '../shell/editor-context'
import { Slot, useSlotContext } from '../slots/Slot'
import { minutes } from '../time'
import { useToolMarks } from '../tools/builtin-tools'
import { useActiveTool } from '../tools/registry'
import { ToolMapLayer } from '../tools/ToolBar'
import type { Engineer, Order, Plan, PlanGeometry, Scenario, Stop, Unassigned } from '../types'
import { goToPoint } from '../map-focus'
import { MapControls } from './MapControls'
import { PLACE_TITLE, PlaceCard, PlaceFocus, type PlaceFocusTarget } from './PlaceCard'
import { OrderCard, OrderHint, type OrderCardVisit } from './OrderCard'
import { baseIcon, homeIcon, engineerIcon, officeIcon, pinBadgeIcon, pinIcon, shortName, visitIcon } from './mapIcons'
import './MapView.css'

const POPUP_PAD_TOP_LEFT: L.PointTuple = [56, 24]
const POPUP_PAD_BOTTOM_RIGHT: L.PointTuple = [64, 24]
const POPUP_MIN_HEIGHT = 160
const POPUP_TIP = 40

interface KeepFramedProps {
  scenario: Scenario
  keep: LatLon | null
}

function scenarioBounds(scenario: Scenario): L.LatLngBounds | null {
  const points: LatLon[] = scenario.orders
    .filter((o) => o.lat !== null && o.lon !== null)
    .map((o) => [o.lat as number, o.lon as number])
  if (scenario.office.lat !== null && scenario.office.lon !== null) {
    points.push([scenario.office.lat, scenario.office.lon])
  }

  return points.length ? L.latLngBounds(points) : null
}

function KeepFramed({ scenario, keep }: KeepFramedProps) {
  const map = useMap()
  const latest = useRef(keep)
  latest.current = keep
  useEffect(() => {
    const bounds = scenarioBounds(scenario)
    let fitting = false
    let moved = false
    const onMoveStart = () => {
      moved ||= !fitting
    }
    const frame = () => {
      if (map.getContainer().clientWidth === 0) {
        return
      }
      map.invalidateSize({ pan: true })
      if (bounds && !moved) {
        fitting = true
        map.fitBounds(bounds, { padding: [28, 28], animate: false })
        fitting = false
      }
      if (latest.current && !map.getBounds().contains(latest.current)) {
        map.panTo(latest.current, { animate: false })
      }
    }
    map.on('movestart', onMoveStart)
    const observer = new ResizeObserver(frame)
    observer.observe(map.getContainer())
    return () => {
      observer.disconnect()
      map.off('movestart', onMoveStart)
    }
  }, [scenario.id, map])
  return null
}

export interface MapFocus {
  orderId: string
  nonce: number
}


interface FlyToFocusProps {
  focus: MapFocus | null
  orders: Record<string, Order>
}

function FlyToFocus({ focus, orders }: FlyToFocusProps) {
  const map = useMap()
  useEffect(() => {
    const point = focus ? orderPoint(orders[focus.orderId]) : null
    if (point) {
      goToPoint(map, point)
    }
  }, [focus, map])
  return null
}

type CanvasInternals = { _map?: L.Map & { _animatingZoom?: boolean }; _update: () => void; _onZoomEnd: () => void }

function idleCanvas(renderer: L.Canvas): CanvasInternals | null {
  const canvas = renderer as unknown as CanvasInternals
  return canvas._map && !canvas._map._animatingZoom ? canvas : null
}

function repaint(renderer: L.Canvas): void {
  idleCanvas(renderer)?._update()
}

function reproject(renderer: L.Canvas): void {
  idleCanvas(renderer)?._onZoomEnd()
}

function NoWheelZoomWhileDragging() {
  const map = useMap()
  useEffect(() => {
    const pause = () => map.scrollWheelZoom.disable()
    const resume = () => map.scrollWheelZoom.enable()
    map.on('dragstart', pause)
    map.on('dragend', resume)
    return () => {
      map.off('dragstart', pause)
      map.off('dragend', resume)
    }
  }, [map])
  return null
}

interface RedrawWhileMovingProps {
  renderer: L.Canvas
}

function RedrawWhileMoving({ renderer }: RedrawWhileMovingProps) {
  const map = useMap()
  useEffect(() => {
    const onZoom = () => reproject(renderer)
    const onMove = () => repaint(renderer)
    map.on('zoom', onZoom)
    map.on('move', onMove)
    return () => {
      map.off('zoom', onZoom)
      map.off('move', onMove)
    }
  }, [map, renderer])
  return null
}

interface RepaintOnChangeProps {
  renderer: L.Canvas
  signal: unknown[]
}

function RepaintOnChange({ renderer, signal }: RepaintOnChangeProps) {
  useEffect(() => {
    const frame = requestAnimationFrame(() => repaint(renderer))
    return () => cancelAnimationFrame(frame)
  }, [renderer, ...signal])
  return null
}

interface FitSelectedRouteProps {
  engineerId: string | null
  points: LatLon[]
  keepView: boolean
}

function FitSelectedRoute({ engineerId, points, keepView }: FitSelectedRouteProps) {
  const map = useMap()
  const saved = useRef<{ center: L.LatLng; zoom: number } | null>(null)
  const latest = useRef({ points, keepView })
  latest.current = { points, keepView }
  useEffect(() => {
    if (!engineerId) {
      if (saved.current && !latest.current.keepView) {
        map.setView(saved.current.center, saved.current.zoom)
      }
      saved.current = null
      return
    }
    if (latest.current.points.length < 2) {
      return
    }
    saved.current ??= { center: map.getCenter(), zoom: map.getZoom() }
    map.fitBounds(L.latLngBounds(latest.current.points), { padding: [48, 48] })
  }, [engineerId, map])
  return null
}

interface PickMapPointProps {
  onPick: ((p: LatLon) => void) | null
}

function PickMapPoint({ onPick }: PickMapPointProps) {
  const map = useMap()
  useEffect(() => {
    map.getContainer().classList.toggle('picking', Boolean(onPick))
  }, [map, onPick])
  useMapEvents({
    click: (e) => onPick?.([e.latlng.lat, e.latlng.lng]),
  })
  return null
}

interface ClearOnEmptyClickProps {
  onClear: (() => void) | null
}

function ClearOnEmptyClick({ onClear }: ClearOnEmptyClickProps) {
  useMapEvents({
    click: () => {
      window.getSelection()?.removeAllRanges()
      onClear?.()
    },
  })
  return null
}

function ForgetClosedPopup() {
  const map = useMap() as L.Map & { _popup?: L.Popup | null }
  useMapEvents({
    popupclose: (event) => {
      if (map._popup === event.popup) {
        map._popup = null
      }
    },
  })
  return null
}

interface MovingLineProps {
  from: LatLon
  color: string
}

function MovingLine({ from, color }: MovingLineProps) {
  const [pointer, setPointer] = useState<LatLon | null>(null)
  useMapEvents({
    mousemove: (event) => setPointer([event.latlng.lat, event.latlng.lng]),
    mouseout: () => setPointer(null),
  })
  if (!pointer) {
    return null
  }

  return <Polyline positions={[from, pointer]} pathOptions={{ color, weight: 2, dashArray: '6 5' }} interactive={false} />
}

export interface CandidatePreview {
  orderId: string
  engineerId: string
  routes: Record<string, string[]>
}

interface MapViewProps {
  scenario: Scenario
  plan: Plan | null
  routesOverride: Record<string, string[]> | null
  geometry: PlanGeometry | null
  roadLegs: RoadLegLookup | null
  selectedOrder: string | null
  selectedEngineer: string | null
  changed: Set<string>
  preview: CandidatePreview | null
  focus: MapFocus | null
  placeFocus: PlaceFocusTarget | null
  required: Set<string>
  onToggleRequired: (orderId: string) => void
  sim: { states: EngineerState[]; clock: number; group: Set<string> | null; onClearGroup: () => void } | null
  pickPoint: ((p: LatLon) => void) | null
  pickedPoint: LatLon | null
  onSelectOrder: (orderId: string | null) => void
  onSelectEngineer: (engineerId: string | null) => void
  colorMode: ColorMode
  onColorMode: (mode: ColorMode) => void
  hoverEngineer: string | null
  dimmed: Set<string>
}

const EMPTY = new Set<string>()
const DIM_OPACITY = 0.12

type VisitInfo = { engineerId: string; n: number }
type StopInfo = Stop & { engineerId: string }

function routeSequences(plan: Plan | null, routesOverride: Record<string, string[]> | null): Record<string, string[]> {
  const sequences: Record<string, string[]> = {}
  if (routesOverride) {
    for (const [id, orders] of Object.entries(routesOverride)) if (orders.length) sequences[id] = orders
  } else {
    for (const route of plan?.routes ?? []) {
      if (route.stops.length) {
        sequences[route.engineer_id] = route.stops.map((stop) => stop.order_id)
      }
    }
  }
  return sequences
}

function stopDetailsByOrder(plan: Plan | null): Record<string, StopInfo> {
  const details: Record<string, StopInfo> = {}
  for (const route of plan?.routes ?? []) {
    for (const stop of route.stops) details[stop.order_id] = { ...stop, engineerId: route.engineer_id }
  }
  return details
}

function visibleVisits(sequences: Record<string, string[]>, preview: CandidatePreview | null): Record<string, VisitInfo> {
  const visits: Record<string, VisitInfo> = {}
  for (const [id, orders] of Object.entries(sequences)) {
    if (preview && preview.routes[id]) {
      continue
    }
    orders.forEach((orderId, index) => (visits[orderId] = { engineerId: id, n: index + 1 }))
  }
  if (preview) {
    for (const [id, orders] of Object.entries(preview.routes)) {
      orders.forEach((orderId, index) => (visits[orderId] = { engineerId: id, n: index + 1 }))
    }
  }
  return visits
}

function completedOrderIdsAt(plan: Plan | null, clock: number | null): Set<string> {
  if (clock === null || !plan) {
    return EMPTY
  }
  const done = new Set<string>()
  for (const route of plan.routes) {
    for (const stop of route.stops) if (minutes(stop.finish) <= clock) done.add(stop.order_id)
  }
  return done
}

function MapViewInner({
  scenario,
  plan,
  routesOverride,
  geometry,
  roadLegs,
  selectedOrder,
  selectedEngineer,
  changed,
  preview,
  focus: mapFocus,
  placeFocus,
  required,
  onToggleRequired,
  sim,
  pickPoint,
  pickedPoint,
  onSelectOrder,
  onSelectEngineer,
  colorMode,
  onColorMode,
  hoverEngineer,
  dimmed,
}: MapViewProps) {
  const renderer = useMemo(() => L.canvas({ tolerance: 6, padding: 0.5 }), [])
  const [map, setMap] = useState<L.Map | null>(null)
  const { cursor } = useEditor()
  const tool = useActiveTool()
  const { moving } = useToolMarks()
  const { props: slotProps } = useSlotContext()
  const t = useT()
  const tokens = useMapColors()
  const colorOf = useEngineerColor()
  const orders = useMemo(() => ordersById(scenario), [scenario])

  const sequences = useMemo(() => routeSequences(plan, routesOverride), [plan, routesOverride])
  const stopInfo = useMemo(() => stopDetailsByOrder(plan), [plan])

  const affected = preview ? new Set(Object.keys(preview.routes)) : null
  const shown = useMemo(() => visibleVisits(sequences, preview), [sequences, preview])

  const unassignedById = useMemo(
    () => Object.fromEntries((plan?.unassigned ?? []).map((u) => [u.order_id, u])) as Record<string, Unassigned>,
    [plan],
  )
  const engineersById = useMemo(
    () => Object.fromEntries(scenario.engineers.map((e) => [e.id, e])) as Record<string, Engineer>,
    [scenario],
  )
  const orderVisit = (orderId: string): OrderCardVisit | null => {
    const info = shown[orderId]
    const engineer = info && engineersById[info.engineerId]
    if (!info || !engineer) {
      return null
    }
    const stop = stopInfo[orderId]
    return {
      engineer,
      color: colorOf(engineer.id),
      n: info.n,
      total: sequences[info.engineerId]?.length ?? info.n,
      stop: stop && stop.engineerId === engineer.id ? stop : null,
    }
  }
  const focus =
    selectedEngineer ?? (selectedOrder && !preview ? shown[selectedOrder]?.engineerId ?? null : null)
  const group = sim?.group ?? null
  const loneOrder = selectedOrder && !preview && !shown[selectedOrder] ? selectedOrder : null
  const faded = (id: string) => {
    if (affected) {
      return !affected.has(id)
    }
    if (hoverEngineer) {
      return hoverEngineer !== id
    }
    if (dimmed.has(id)) {
      return true
    }
    if (loneOrder) {
      return true
    }
    if (focus !== null) {
      return focus !== id
    }
    return group !== null && !group.has(id)
  }
  const clickEngineer = (id: string, point: L.LatLng) => {
    if (tool?.onEngineerClick) {
      tool.onEngineerClick(id, slotProps)
      return
    }
    if (tool?.onMapClick) {
      tool.onMapClick({ lat: point.lat, lon: point.lng }, slotProps)
      return
    }
    onSelectEngineer(selectedEngineer === id ? null : id)
  }
  const clickOrder = (orderId: string, point: L.LatLng) => {
    if (tool?.onOrderClick) {
      tool.onOrderClick(orderId, slotProps)
      return
    }
    if (tool?.onMapClick) {
      tool.onMapClick({ lat: point.lat, lon: point.lng }, slotProps)
      return
    }
    onSelectOrder(orderId)
  }
  const pickEngineer = (id: string | null) => (id && tool?.onEngineerClick ? tool.onEngineerClick(id, slotProps) : onSelectEngineer(id))
  const plainClicks = !tool?.onOrderClick && !tool?.onMapClick
  const picked = moving !== null && moving === selectedOrder ? moving : null
  const movingFrom = picked ? orderPoint(orders[picked]) : null
  const popupMaxHeight = map ? Math.max(POPUP_MIN_HEIGHT, map.getSize().y - POPUP_PAD_TOP_LEFT[1] - POPUP_PAD_BOTTOM_RIGHT[1] - POPUP_TIP) : undefined
  const clickMap = tool?.onMapClick
    ? (point: LatLon) => tool.onMapClick?.({ lat: point[0], lon: point[1] }, slotProps)
    : null
  const clearSelection =
    (selectedEngineer || selectedOrder || group) && !pickPoint
      ? () => {
          onSelectOrder(null)
          sim?.onClearGroup()
        }
      : null
  const engineerStates = sim?.states ?? (cursor ? Object.values(cursor.engineers) : [])
  const pending = sim ? EMPTY : cursor?.pendingOrders ?? EMPTY

  const center: LatLon = [scenario.office.lat ?? 55.75, scenario.office.lon ?? 37.62]
  const places = useMemo(() => startPlaces(scenario), [scenario])
  const officePoint = places.find((place) => place.kind === 'office')?.point ?? null
  const bounds = useMemo(() => scenarioBounds(scenario), [scenario])
  const toolCursor = tool?.cursor ? ({ '--mp-cursor': tool.cursor } as CSSProperties) : undefined

  const routePath = (id: string, list: string[], ownPlanRoute: boolean): LatLon[][] =>
    routePieces(id, list, straightPath(id, list, scenario, orders), ownPlanRoute ? { geometry } : { roadLegs })

  const selectedRoutePoints = useMemo(
    () => (selectedEngineer && sequences[selectedEngineer] ? straightPath(selectedEngineer, sequences[selectedEngineer], scenario, orders) : []),
    [selectedEngineer, sequences, scenario, orders],
  )

  const simDone = useMemo(() => completedOrderIdsAt(plan, sim?.clock ?? null), [sim, plan])

  return (
    <div className={toolCursor ? 'map-shell mp-tool' : 'map-shell'} style={toolCursor}>
      {map && <MapControls map={map} bounds={bounds} office={officePoint} colorMode={colorMode} onColorMode={onColorMode} />}
      <MapContainer
        ref={setMap}
        center={center}
        zoom={11}
        zoomSnap={1}
        zoomControl={false}
        className="leaflet-container"
        preferCanvas
        renderer={renderer}
        attributionControl={false}
      >
        <AttributionControl position="bottomright" prefix={false} />
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
          url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        <KeepFramed scenario={scenario} keep={selectedOrder ? orderPoint(orders[selectedOrder]) : null} />
        <FlyToFocus focus={mapFocus} orders={orders} />
        <RedrawWhileMoving renderer={renderer} />
        <NoWheelZoomWhileDragging />
        <RepaintOnChange renderer={renderer} signal={[sequences, geometry, roadLegs, plan, preview]} />
        <FitSelectedRoute engineerId={selectedEngineer} points={selectedRoutePoints} keepView={selectedOrder !== null} />
        <PickMapPoint onPick={pickPoint ?? clickMap} />
        <ClearOnEmptyClick onClear={pickPoint || clickMap ? null : clearSelection} />
        <Slot name="map-layer" />
        <ToolMapLayer />
        <ForgetClosedPopup />
        {movingFrom && <MovingLine from={movingFrom} color={tokens.signal} />}

        {Object.entries(sequences).map(([id, list]) => {
          const color = colorOf(id)
          const isAffected = affected?.has(id)
          const positions = routePath(id, list, !routesOverride)
          if (!positions.length) {
            return null
          }
          return (
            <Polyline
              key={`r-${id}-${isAffected ? 'old' : 'cur'}`}
              positions={positions}
              pathOptions={{
                color,
                weight: isAffected ? 2.5 : focus === id || hoverEngineer === id ? 5 : 3,
                opacity: isAffected ? 0.5 : faded(id) ? DIM_OPACITY : hoverEngineer === id ? 1 : sim ? 0.7 : 0.8,
                dashArray: isAffected ? '6 7' : undefined,
              }}
              bubblingMouseEvents={false}
              eventHandlers={{ click: (event) => clickEngineer(id, event.latlng) }}
            />
          )
        })}
        {plan?.routes.flatMap((route) =>
          (route.travel_history ?? []).map((trace, index) => {
            const spent = t('ui.map.travel.spent', { distance: formatKm(trace.distance_km, 2), duration: formatDuration(trace.travel_min) })
            return (
              <Fragment key={`spent-${route.engineer_id}-${index}`}>
                {trace.path.length > 1 && (
                  <Polyline positions={trace.path} pathOptions={{ color: tokens.muted, weight: 4, dashArray: '5 5', opacity: 0.85 }}>
                    <Tooltip>{trace.source === 'estimated' ? t('ui.map.travel.estimated', { text: spent }) : spent}</Tooltip>
                  </Polyline>
                )}
                {trace.path.length > 0 && (
                  <CircleMarker center={trace.path[trace.path.length - 1]} radius={5} pathOptions={{ color: tokens.warn, fillOpacity: 1 }}>
                    <Tooltip>{t('ui.map.travel.turn', { time: trace.finished_at })}</Tooltip>
                  </CircleMarker>
                )}
              </Fragment>
            )
          }),
        )}
        {preview &&
          Object.entries(preview.routes).map(([id, list]) => (
            <Polyline
              key={`p-${id}`}
              positions={routePath(id, list, false)}
              pathOptions={{ color: colorOf(id), weight: 5, opacity: 0.95 }}
            />
          ))}

        {scenario.orders.map((order) => {
          const p = orderPoint(order)
          if (!p) {
            return null
          }
          const info = shown[order.id]
          const selected = selectedOrder === order.id
          const visit = orderVisit(order.id)
          const pinned = required.has(order.id)
          const tooltip = (
            <>
              <Tooltip direction="top" offset={[0, -8]}>
                <OrderHint order={order} visit={visit} />
              </Tooltip>
              {sim && plainClicks && (
                <Popup offset={[0, -6]} className="order-popup" minWidth={320} maxWidth={320} maxHeight={popupMaxHeight} autoPanPaddingTopLeft={POPUP_PAD_TOP_LEFT} autoPanPaddingBottomRight={POPUP_PAD_BOTTOM_RIGHT}>
                  <OrderCard
                    order={order}
                    visit={visit}
                    unassigned={unassignedById[order.id] ?? null}
                    now={sim.clock}
                    onSelectEngineer={onSelectEngineer}
                    required={pinned}
                    onToggleRequired={() => onToggleRequired(order.id)}
                  />
                </Popup>
              )}
            </>
          )
          if (!info) {
            const open = !plan && !routesOverride
            const quiet = (loneOrder && !selected) || pending.has(order.id)
            return (
              <Fragment key={`o-${order.id}`}>
                <CircleMarker
                  center={p}
                  radius={selected ? 11 : order.priority === 'urgent' ? 7 : 5.5}
                  pathOptions={{
                    color: picked === order.id ? tokens.signal : selected ? tokens.ink : open ? tokens['on-mark'] : tokens.warn,
                    weight: selected ? 3.5 : open ? 1.5 : 2.5,
                    dashArray: picked === order.id ? '4 3' : undefined,
                    opacity: quiet ? 0.6 : 1,
                    fillColor: open ? tokens.faint : tokens['warn-soft'],
                    fillOpacity: quiet ? 0.45 : affected || focus ? 0.5 : 0.95,
                  }}
                  bubblingMouseEvents={false}
                  eventHandlers={{ click: (event) => clickOrder(order.id, event.latlng) }}
                >
                  {tooltip}
                </CircleMarker>
                {pinned && <Marker position={p} icon={pinBadgeIcon} interactive={false} keyboard={false} zIndexOffset={2500} />}
              </Fragment>
            )
          }
          const color = colorOf(info.engineerId)
          const mods: string[] = []
          const stop = stopInfo[order.id]
          if (stop?.locked) {
            mods.push('locked')
          }
          if (changed.has(order.id)) {
            mods.push('changed')
          }
          if (pinned) {
            mods.push('pinned')
          }
          if (picked === order.id) {
            mods.push('moving')
          }
          if (order.priority === 'urgent') {
            mods.push('urgent')
          }
          if (selected || (preview && preview.orderId === order.id)) {
            mods.push('selected')
          }
          if ((faded(info.engineerId) || pending.has(order.id)) && !selected) {
            mods.push('faint')
          }
          if (sim && simDone.has(order.id)) {
            mods.push('done')
          }
          return (
            <Marker
              key={`o-${order.id}`}
              position={p}
              icon={visitIcon(info.n, color, mods)}
              zIndexOffset={selected ? 1000 : mods.includes('faint') ? -500 : 0}
              keyboard={false}
              eventHandlers={{ click: (event) => clickOrder(order.id, event.latlng) }}
            >
              {tooltip}
            </Marker>
          )
        })}

        {places.map((place) =>
          place.point ? (
            <Marker key={`place-${place.key}`} position={place.point} icon={place.kind === 'office' ? officeIcon : place.kind === 'home' ? homeIcon : baseIcon}>
              <Tooltip direction="top" offset={[0, -10]}>
                {t('ui.map.place.tip', { place: PLACE_TITLE[place.kind], address: displayAddress(place.address) })}
              </Tooltip>
              <Popup className="order-popup" minWidth={320} maxWidth={320} maxHeight={popupMaxHeight} autoPanPaddingTopLeft={POPUP_PAD_TOP_LEFT} autoPanPaddingBottomRight={POPUP_PAD_BOTTOM_RIGHT}>
                <PlaceCard title={PLACE_TITLE[place.kind]} address={displayAddress(place.address)} point={place.point} engineers={place.engineers}
                  colorOf={colorOf} onSelectEngineer={pickEngineer}
                />
              </Popup>
            </Marker>
          ) : null,
        )}
        <PlaceFocus focus={placeFocus} />

        {engineerStates.map((state) => {
          if (!state.position) {
            return null
          }
          const engineer = scenario.engineers.find((e) => e.id === state.engineerId)
          if (!engineer) {
            return null
          }
          return (
            <Marker
              key={`em-${state.engineerId}`}
              position={state.position}
              icon={engineerIcon(shortName(engineer.name), colorOf(engineer.id), state.status, faded(engineer.id))}
              zIndexOffset={faded(engineer.id) ? 1500 : 2000}
              keyboard={false}
              eventHandlers={{ click: (event) => clickEngineer(engineer.id, event.latlng) }}
            >
              <Tooltip direction="top" offset={[0, -14]}>
                {t('ui.map.engineer.tip', { name: engineer.name, status: t(`ui.map.status.${state.status}`) })}
                {state.orderId && <> · {state.orderId}</>}
              </Tooltip>
            </Marker>
          )
        })}

        {pickedPoint && <Marker position={pickedPoint} icon={pinIcon} zIndexOffset={3000} />}
      </MapContainer>
    </div>
  )
}

export const MapView = memo(MapViewInner)
