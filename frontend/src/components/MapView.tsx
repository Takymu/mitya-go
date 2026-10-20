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

import { useEngineerColor, useEngineerFocus, useMapColors, type ColorMode } from '../colors'
import { displayAddress, ordersById } from '../derive'
import { orderPoint, startPlaces, startPoint, straightPath, type LatLon, type RoadLegLookup } from '../geo'
import { usePaths } from '../data/hooks'
import { useT } from '../i18n/I18nProvider'
import type { EngineerState } from '../sim'
import { useEditor } from '../shell/editor-context'
import { Slot, useSlotContext } from '../slots/Slot'
import { OrderFeedback } from './OrderFeedback'
import { minutes } from '../time'
import { useToolMarks } from '../tools/builtin-tools'
import { useActiveTool } from '../tools/registry'
import { ToolMapLayer } from '../tools/ToolBar'
import type { Engineer, Order, Plan, PlanGeometry, Scenario, Stop, Unassigned } from '../types'
import { goToPoint } from '../map-focus'
import { mapFaded } from '../map/fade'
import { TrailLegend } from '../map/TrailLegend'
import { TrailsLayer } from '../map/TrailsLayer'
import { pathsFromPlan, routeShapeSegments } from '../map/trailPaths'
import { RouteLoading } from '../map/RouteLoading'
import { trailStyle } from '../map/trailStyle'
import { parkingLayerVisits } from '../map/trailLayer'
import { useParking } from '../map/useParking'
import { MapZoom } from '../map/MapZoom'
import { useCursorStates } from '../map/useCursorStates'
import { publicTripSegments, usePublicTrips, type TripSegment } from '../map/usePublicTrips'
import { groundTransitAttribution } from '../map/groundTransitAttribution'
import { completedActual, fieldPaths, realEngineerStates } from '../day/real-day'
import { useRealDay } from '../day/use-real-day'
import { MapControls, useRouteTrails } from './MapControls'
import { PLACE_TITLE, PlaceCard, PlaceFocus, type PlaceFocusTarget } from './PlaceCard'
import { OrderCard, type OrderCardVisit } from './OrderCard'
import { useMapContextMenu, type MapMenuTarget } from '../useMapInteraction'
import { MapContextMenu, MapPointDetails } from './MapContextMenu'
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

interface FitSelectedRouteProps {
  frame: string | null
  points: LatLon[]
  keepView: boolean
}

function FitSelectedRoute({ frame, points, keepView }: FitSelectedRouteProps) {
  const map = useMap()
  const saved = useRef<{ center: L.LatLng; zoom: number } | null>(null)
  const latest = useRef({ points, keepView })
  latest.current = { points, keepView }
  useEffect(() => {
    if (!frame) {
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
  }, [frame, map])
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

function EmptyMapContext({ onOpen, onClose }: { onOpen: (event: L.LeafletMouseEvent) => void; onClose: () => void }) {
  useMapEvents({ contextmenu: onOpen, movestart: onClose, click: onClose })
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
  onHoverEngineer?: (engineerId: string | null) => void
  colorMode: ColorMode
  onColorMode: (mode: ColorMode) => void
  hoverEngineer: string | null
  dimmed: Set<string>
}

const EMPTY = new Set<string>()
const DIM_OPACITY = 0.12
const FOCUS_OPACITY = 0.35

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
  onHoverEngineer,
  colorMode,
  onColorMode,
  hoverEngineer,
  dimmed,
}: MapViewProps) {
  const [map, setMap] = useState<L.Map | null>(null)
  const contextMenu = useMapContextMenu()
  const [inspectedPoint, setInspectedPoint] = useState<LatLon | null>(null)
  const [isolatedEngineer, setIsolatedEngineer] = useState<string | null>(null)
  const [copyResult, setCopyResult] = useState<string | null>(null)
  const { cursor, workspace, sim: daySimulation, kernelDayId, kernel } = useEditor()
  const dayCursor = useCursorStates(workspace === 'day' ? daySimulation.clock : null)
  const displayCursor = workspace === 'day' ? dayCursor : cursor
  const [routesVisible, setRoutesVisible] = useRouteTrails(workspace)
  const real = useRealDay()
  const tool = useActiveTool()
  const { moving } = useToolMarks()
  const { props: slotProps } = useSlotContext()
  const t = useT()
  const tokens = useMapColors()
  const colorOf = useEngineerColor()
  const focus = useEngineerFocus()
  const svgRenderer = useMemo(() => L.svg(), [])
  const orders = useMemo(() => ordersById(scenario), [scenario])
  const pathsView = usePaths(plan?.id ?? null, map ? (points) => {
    const bounds = map.getBounds()
    return points.some((point, index) => bounds.contains(point) || index > 0 && bounds.intersects(L.latLngBounds([points[index - 1], point])))
  } : undefined).data
  const trails = useMemo(
    () => !routesOverride && plan && (geometry || pathsView?.plan?.id === plan.id)
      ? pathsView && pathsView.plan?.id === plan.id ? pathsView : pathsFromPlan(plan, scenario, orders, geometry)
      : null,
    [pathsView, plan, scenario, orders, geometry, routesOverride],
  )
  const realTrails = useMemo(() => (real.active ? fieldPaths(real.field) : null), [real.active, real.field])
  const shownTrails = realTrails ?? trails
  const visibleTrails = useMemo(() => shownTrails && isolatedEngineer ? {
    ...shownTrails,
    legs: { [isolatedEngineer]: shownTrails.legs[isolatedEngineer] ?? [] },
    estimated: { [isolatedEngineer]: shownTrails.estimated[isolatedEngineer] ?? [] },
    detours: { [isolatedEngineer]: shownTrails.detours[isolatedEngineer] ?? [] },
  } : shownTrails, [shownTrails, isolatedEngineer])
  const parkingView = useParking(!routesOverride && kernel.enabled('parking') ? kernelDayId : null, plan?.id ?? null)
  const parking = useMemo(() => {
    if (real.active && !parkingView.simulated) {
      return []
    }
    const reached = real.active ? new Set(Object.values(real.day?.actual ?? {}).flatMap((route) => route.visits.filter((visit) => visit.arrive * 60 <= (real.day?.at_s ?? 0)).map((visit) => visit.order_id))) : undefined
    return parkingLayerVisits(parkingView.data?.visits ?? [], orders, workspace === 'day' ? real.active ? real.day?.at_s ?? 0 : daySimulation.clock * 60 : null, reached)
  }, [parkingView.data, parkingView.simulated, orders, workspace, daySimulation.clock, real.active, real.day])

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
  const publicRoutes = useMemo(() => Object.fromEntries(
    Object.entries(sequences)
      .filter(([id]) => !routesOverride && engineersById[id]?.transport === 'public')
      .map(([id]) => [id, shownTrails?.legs[id] ?? []])
      .filter(([, legs]) => (legs as LatLon[][]).some((line) => line.length > 1)),
  ) as Record<string, LatLon[][]>, [sequences, routesOverride, engineersById, shownTrails])
  const publicTrips = usePublicTrips(publicRoutes, slotProps.dayId, slotProps.planId)
  const publicSegments = useMemo(() => Object.fromEntries(
    Object.entries(publicRoutes).map(([id, fallback]) => {
      const answer = publicTrips[id]
      const segments = publicTripSegments(answer, fallback, shownTrails?.estimated[id] ?? [])
      return [id, segments]
    }),
  ) as Record<string, TripSegment[]>, [publicTrips, publicRoutes, shownTrails])
  const totalLegs = Object.values(sequences).reduce((sum, list) => sum + list.length, 0)
  const completedLegs = Object.entries(sequences).reduce((sum, [id, list]) => {
    if (publicRoutes[id]) {
      return sum + (publicTrips[id] ? list.length : 0)
    }
    if (!routesOverride && geometry?.legs?.[id]) {
      return sum + geometry.legs[id].length
    }
    const segments = routeShapeSegments(id, list, straightPath(id, list, scenario, orders), routesOverride ? null : geometry, routesOverride ? roadLegs : null)
    return sum + (segments.length === 1 && !geometry?.legs?.[id] && !routesOverride ? list.length : segments.length)
  }, 0)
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
  const focusedEngineer =
    selectedEngineer ?? (selectedOrder && !preview ? shown[selectedOrder]?.engineerId ?? null : null)
  const group = sim?.group ?? null
  const loneOrder = selectedOrder && !preview && !shown[selectedOrder] ? selectedOrder : null
  const fadeState = { affected, hoverEngineer, dimmed, loneOrder: loneOrder !== null, focus, focusedEngineer, group }
  const faded = (id: string) => mapFaded(id, fadeState)
  const hovered = (id: string) => focus.hovered !== null && (id === focus.hovered || focus.selected.has(id))
  const trailOpacity = (id: string) => (focus.hovered === null ? (faded(id) ? 0.15 : 1) : focus.hovered === id ? 1 : focus.selected.has(id) ? focus.opacityOf(id) : 0.15)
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
  const engineerStates = real.active
    ? real.day === null ? [] : Object.values(realEngineerStates(real.day, real.field, plan?.routes, real.planned))
    : sim?.states ?? (displayCursor ? Object.values(displayCursor.engineers) : [])
  const pending = sim ? EMPTY : displayCursor?.pendingOrders ?? EMPTY

  const openContext = (kind: MapMenuTarget['kind'], event: L.LeafletMouseEvent, id?: string) => {
    if (!map || workspace === 'analysis') {
      return
    }
    L.DomEvent.stop(event.originalEvent)
    const returnFocus = event.originalEvent.target instanceof HTMLElement && event.originalEvent.target.tabIndex >= 0
      ? event.originalEvent.target : map.getContainer()
    contextMenu.open({ kind, id, point: [event.latlng.lat, event.latlng.lng], x: event.originalEvent.clientX, y: event.originalEvent.clientY, returnFocus })
  }

  useEffect(() => {
    if (!map || workspace === 'analysis') {
      return
    }
    const container = map.getContainer()
    container.setAttribute('aria-label', t('ui.map.context.map'))
    const onKey = (event: KeyboardEvent) => {
      if (event.defaultPrevented || !(event.key === 'ContextMenu' || (event.key === 'F10' && event.shiftKey))) {
        return
      }
      const element = event.target
      if (!(element instanceof HTMLElement) || element.closest('input, textarea, select, [contenteditable="true"], [role="menu"], [role="dialog"]')) {
        return
      }
      if (!selectedOrder && !selectedEngineer && !container.contains(element)) {
        return
      }
      const point = selectedOrder ? orderPoint(orders[selectedOrder]) : selectedEngineer
        ? engineerStates.find((state) => state.engineerId === selectedEngineer)?.position ?? startPoint(engineersById[selectedEngineer], scenario)
        : [map.getCenter().lat, map.getCenter().lng] as LatLon
      if (!point) {
        return
      }
      event.preventDefault()
      event.stopPropagation()
      const position = map.latLngToContainerPoint(point)
      const bounds = container.getBoundingClientRect()
      contextMenu.open({ kind: selectedOrder ? 'order' : selectedEngineer ? 'engineer' : 'point', id: selectedOrder ?? selectedEngineer ?? undefined, point, x: bounds.left + position.x, y: bounds.top + position.y, returnFocus: element })
    }
    document.addEventListener('keydown', onKey)
    return () => document.removeEventListener('keydown', onKey)
  }, [map, workspace, selectedOrder, selectedEngineer, orders, engineersById, engineerStates, scenario, contextMenu.open, t])

  useEffect(() => {
    setIsolatedEngineer(null)
    setInspectedPoint(null)
    contextMenu.close()
  }, [scenario.id, workspace, contextMenu.close])

  const center: LatLon = [scenario.office.lat ?? 55.75, scenario.office.lon ?? 37.62]
  const places = useMemo(() => startPlaces(scenario), [scenario])
  const officePoint = places.find((place) => place.kind === 'office')?.point ?? null
  const bounds = useMemo(() => scenarioBounds(scenario), [scenario])
  const toolCursor = tool?.cursor ? ({ '--mp-cursor': tool.cursor } as CSSProperties) : undefined

  const selectedRoutePoints = useMemo(() => {
    const ids = focus.active ? [...focus.selected] : selectedEngineer ? [selectedEngineer] : []
    return ids.flatMap((id) => (sequences[id] ? straightPath(id, sequences[id], scenario, orders) : []))
  }, [focus.active, focus.selected, selectedEngineer, sequences, scenario, orders])

  const simDone = useMemo(() => (real.active ? completedActual(real.day) : completedOrderIdsAt(plan, sim?.clock ?? null)), [real.active, real.day, sim, plan])

  return (
    <div className={toolCursor ? 'map-shell mp-tool' : 'map-shell'} style={toolCursor}>
      <RouteLoading key={plan?.id} completed={completedLegs} total={totalLegs} />
      {map && <MapControls map={map} bounds={bounds} office={officePoint} colorMode={colorMode} onColorMode={onColorMode}
        routesVisible={routesVisible} onRoutesVisible={setRoutesVisible}>
        {routesVisible && shownTrails && <TrailLegend />}
      </MapControls>}
      {copyResult && <div className="mp-context-status" role="status">{copyResult}<button type="button" onClick={() => setCopyResult(null)}>{t('ui.common.close')}</button></div>}
      {contextMenu.target && <MapContextMenu target={contextMenu.target} onClose={contextMenu.close} onInspect={setInspectedPoint} isolated={isolatedEngineer} onIsolate={setIsolatedEngineer} onCopy={(point) => {
        const coordinates = point.map((coordinate) => coordinate.toFixed(6)).join(', ')
        if (!navigator.clipboard) {
          setCopyResult(t('ui.map.context.copy-failed'))
          return
        }
        void navigator.clipboard.writeText(coordinates).then(() => setCopyResult(t('ui.map.context.copied')), () => setCopyResult(t('ui.map.context.copy-failed')))
      }} />}
      <MapContainer
        ref={setMap}
        center={center}
        zoom={11}
        zoomSnap={0.1}
        zoomDelta={1}
        wheelPxPerZoomLevel={240}
        wheelDebounceTime={16}
        renderer={svgRenderer}
        zoomControl={false}
        className="leaflet-container"
        attributionControl={false}
      >
        <AttributionControl position="bottomright" prefix={false} />
        <TileLayer
          attribution={`&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>${routesVisible ? groundTransitAttribution(publicTrips, t) : ''}`}
          url="https://tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        <KeepFramed scenario={scenario} keep={selectedOrder ? orderPoint(orders[selectedOrder]) : null} />
        <FlyToFocus focus={mapFocus} orders={orders} />
        <FitSelectedRoute frame={focus.active ? [...focus.selected].join(',') : selectedEngineer} points={selectedRoutePoints} keepView={selectedOrder !== null} />
        <PickMapPoint onPick={pickPoint ?? clickMap} />
        <ClearOnEmptyClick onClear={pickPoint || clickMap ? null : clearSelection} />
        <Slot name="map-layer" />
        <ToolMapLayer />
        <ForgetClosedPopup />
        <EmptyMapContext onOpen={(event) => openContext('point', event)} onClose={contextMenu.close} />
        {inspectedPoint && <Popup position={inspectedPoint} className="order-popup" minWidth={320} maxWidth={320} maxHeight={popupMaxHeight} autoPanPaddingTopLeft={POPUP_PAD_TOP_LEFT} autoPanPaddingBottomRight={POPUP_PAD_BOTTOM_RIGHT} eventHandlers={{ remove: () => setInspectedPoint(null) }}>
          <MapPointDetails point={inspectedPoint} scenario={scenario} states={engineerStates} onSelectOrder={onSelectOrder} onSelectEngineer={onSelectEngineer} />
        </Popup>}
        {movingFrom && <MovingLine from={movingFrom} color={tokens.signal} />}

        {routesVisible && Object.entries(sequences).map(([id, list]) => {
          if (isolatedEngineer && isolatedEngineer !== id) {
            return null
          }
          const color = focus.colorOf(id)
          const isAffected = affected?.has(id)
          const transport = engineersById[id]?.transport ?? 'car'
          const segments = publicSegments[id] ?? routeShapeSegments(id, list, straightPath(id, list, scenario, orders), routesOverride ? null : geometry, routesOverride ? roadLegs : null).map((segment) => ({ ...segment, mode: transport }))
          return (
            <Fragment key={`r-${id}-${isAffected ? 'old' : 'cur'}`}>
              {segments.map((segment, index) => {
                const style = trailStyle({ transport: segment.mode, travelled: false, estimated: segment.estimated })
                return <Polyline
                  key={index}
                  positions={segment.path}
                  pathOptions={{
                    className: segment.estimated ? 'route-estimated-leg' : segment.mode === 'foot' ? 'route-walk-leg' : segment.mode === 'public' ? 'route-public-leg' : undefined,
                    color,
                    weight: isAffected ? 2.5 : focusedEngineer === id || hoverEngineer === id ? style.weight + 1.5 : style.weight,
                    opacity: isAffected ? 0.5 : focus.hovered !== null ? focus.opacityOf(id) : focus.dimmed(id) ? FOCUS_OPACITY : faded(id) ? DIM_OPACITY : sim ? 0.7 : 0.8,
                    dashArray: isAffected ? '6 7' : focus.cueOf(id) === 'alt' ? '10 5' : style.dashArray,
                  }}
                  bubblingMouseEvents={false}
                  eventHandlers={{
                    mouseover: () => onHoverEngineer?.(id),
                    mouseout: () => onHoverEngineer?.(null),
                    click: (event) => clickEngineer(id, event.latlng),
                    contextmenu: (event) => openContext('engineer', event, id),
                  }}
                >
                  <Tooltip direction="top">{t(segment.estimated ? 'ui.map.trail.estimated' : `ui.map.trail.${segment.mode}`)}</Tooltip>
                </Polyline>
              })}
            </Fragment>
          )
        })}
        {routesVisible && visibleTrails && <TrailsLayer paths={visibleTrails} engineers={engineersById} dimmed={faded} opacityOf={trailOpacity} allLegs={realTrails !== null}
          segments={publicSegments} parking={isolatedEngineer ? parking.filter(({ visit }) => visit.engineer_id === isolatedEngineer) : parking} selectedEngineer={focusedEngineer} onSelectEngineer={(id, point) => clickEngineer(id, L.latLng(point))} onHoverEngineer={onHoverEngineer} />}
        {routesVisible && preview &&
          Object.entries(preview.routes).filter(([id]) => !isolatedEngineer || isolatedEngineer === id).flatMap(([id, list]) => routeShapeSegments(id, list, straightPath(id, list, scenario, orders), null, roadLegs).map((segment, index) => (
            <Polyline
              key={`p-${id}-${index}`}
              positions={segment.path}
              pathOptions={{ color: focus.colorOf(id), weight: 5, opacity: focus.hovered !== null ? focus.opacityOf(id) : focus.dimmed(id) ? FOCUS_OPACITY : 0.95, dashArray: trailStyle({ transport: engineersById[id]?.transport ?? 'car', travelled: false, estimated: segment.estimated }).dashArray }}
            />
          )))}

        {scenario.orders.map((order) => {
          const p = orderPoint(order)
          if (!p) {
            return null
          }
          const info = shown[order.id]
          if (isolatedEngineer && info?.engineerId !== isolatedEngineer) {
            return null
          }
          const selected = selectedOrder === order.id
          const visit = orderVisit(order.id)
          const pinned = required.has(order.id)
          const tooltip = (
            <>
              <Tooltip direction="top" offset={[0, -8]} className="order-tooltip">
                <OrderHoverHint order={order} visit={visit} />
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
                    fillOpacity: quiet ? 0.45 : affected || focusedEngineer || focus.active ? 0.5 : 0.95,
                  }}
                  bubblingMouseEvents={false}
                  eventHandlers={{ click: (event) => clickOrder(order.id, event.latlng), contextmenu: (event) => openContext('order', event, order.id) }}
                >
                  {tooltip}
                </CircleMarker>
                {pinned && <Marker position={p} icon={pinBadgeIcon} interactive={false} keyboard={false} zIndexOffset={2500} />}
              </Fragment>
            )
          }
          const color = focus.colorOf(info.engineerId)
          const engineer = info.n === 1 ? engineersById[info.engineerId] : null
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
          if (((faded(info.engineerId) && !hovered(info.engineerId)) || pending.has(order.id)) && !selected) {
            mods.push('faint')
          }
          if (sim && simDone.has(order.id)) {
            mods.push('done')
          }
          return (
            <Marker
              key={`o-${order.id}`}
              position={p}
              icon={visitIcon(info.n, color, mods, engineer ? shortName(engineer.name) : undefined)}
              zIndexOffset={selected ? 1000 : mods.includes('faint') ? -500 : 0}
              opacity={hovered(info.engineerId) && info.engineerId !== focus.hovered ? focus.opacityOf(info.engineerId) : 1}
              keyboard={false}
              eventHandlers={{
                mouseover: () => onHoverEngineer?.(info.engineerId),
                mouseout: () => onHoverEngineer?.(null),
                click: (event) => clickOrder(order.id, event.latlng),
                contextmenu: (event) => openContext('order', event, order.id),
              }}
            >
              {tooltip}
            </Marker>
          )
        })}

        {places.map((place) =>
          place.point ? (
            <Marker key={`place-${place.key}`} position={place.point} title={PLACE_TITLE[place.kind]} icon={place.kind === 'office' ? officeIcon : place.kind === 'home' ? homeIcon : baseIcon}>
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
          if (!state.position || (isolatedEngineer && state.engineerId !== isolatedEngineer)) {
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
              icon={engineerIcon(shortName(engineer.name), focus.colorOf(engineer.id), state.status, faded(engineer.id) && !hovered(engineer.id))}
              zIndexOffset={faded(engineer.id) ? 1500 : 2000}
              opacity={hovered(engineer.id) && engineer.id !== focus.hovered ? focus.opacityOf(engineer.id) : 1}
              keyboard={false}
              eventHandlers={{
                mouseover: () => onHoverEngineer?.(engineer.id),
                mouseout: () => onHoverEngineer?.(null),
                click: (event) => clickEngineer(engineer.id, event.latlng),
                contextmenu: (event) => openContext('engineer', event, engineer.id),
              }}
            >
              <Tooltip direction="top" offset={[0, -14]}>
                {t('ui.map.engineer.tip', { name: engineer.name, status: state.activity ?? t(`ui.map.status.${state.status}`) })}
                {state.orderId && <> · {state.orderId}</>}
              </Tooltip>
            </Marker>
          )
        })}

        {pickedPoint && <Marker position={pickedPoint} icon={pinIcon} zIndexOffset={3000} />}
        <MapZoom />
      </MapContainer>
    </div>
  )
}

export const MapView = memo(MapViewInner)

export function OrderHoverHint({ order, visit }: { order: Order; visit: OrderCardVisit | null }) {
  const t = useT()
  return (
    <div className="order-tip">
      <b className="order-tip-id">{order.id}</b>
      <span>{t('ui.map.order.window', { start: order.window_start, end: order.window_end })}</span>
      <span className={visit ? undefined : 'tip-warn'}>
        {visit ? visit.stop ? t('ui.map.order.engineerStart', { name: visit.engineer.name, time: visit.stop.start }) : visit.engineer.name : t('ui.map.order.unplaced')}
      </span>
      <OrderFeedback orderId={order.id} />
    </div>
  )
}
