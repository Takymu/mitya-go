// @vitest-environment jsdom
import { act, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import L from 'leaflet'
import { MapContainer, Polyline } from 'react-leaflet'
import { afterEach, expect, it, vi } from 'vitest'

import { MapZoom } from '../src/map/MapZoom'
import { TrailsLayer } from '../src/map/TrailsLayer'
import { parkingLayerVisits } from '../src/map/trailLayer'
import type { Engineer, Order } from '../src/types'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

let root: Root | null = null
let host: HTMLDivElement | null = null

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
  vi.useRealTimers()
  vi.restoreAllMocks()
})

function mount(children: ReactNode, renderer = L.svg(), zoom = 10) {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  let map: L.Map | null = null
  act(() => {
    root!.render(
      <MapContainer center={[55.75, 37.62]} zoom={zoom} zoomSnap={0.1} zoomDelta={1}
        wheelPxPerZoomLevel={240} wheelDebounceTime={16} renderer={renderer} ref={(instance) => { map = instance }}>
        {children}
      </MapContainer>,
    )
  })
  return { map: map!, host: host!, renderer }
}

it('accumulates wheel turns while the preceding zoom is still in progress', () => {
  const { map, host } = mount(<MapZoom />)
  const flyTo = vi.spyOn(map, 'flyTo').mockImplementation(() => map)
  vi.useFakeTimers()

  for (let turn = 0; turn < 3; turn += 1) {
    const event = new WheelEvent('wheel', { deltaY: -120, bubbles: true, cancelable: true })
    act(() => {
      host.querySelector('.leaflet-container')!.dispatchEvent(event)
      vi.advanceTimersByTime(16)
    })
    expect(event.defaultPrevented).toBe(true)
  }

  expect(flyTo).toHaveBeenCalledTimes(3)
  const zooms = flyTo.mock.calls.map((call) => call[1]!)
  expect(zooms[1]).toBeGreaterThan(zooms[0])
  expect(zooms[2]).toBeGreaterThan(zooms[1])
  expect(zooms[0] % 1).not.toBe(0)
  expect(map.options.zoomDelta).toBe(1)

  map.fire('dragstart')
  act(() => {
    host.querySelector('.leaflet-container')!.dispatchEvent(new WheelEvent('wheel', { deltaY: -120, bubbles: true, cancelable: true }))
    vi.advanceTimersByTime(16)
  })
  expect(flyTo).toHaveBeenCalledTimes(3)
})

it('places route, trail and parking lines in one SVG renderer', () => {
  const renderer = L.svg()
  const visit = {
    engineer_id: 'E1', order_id: 'A', kind: 'street',
    spot: { lat: 55.75, lon: 37.62 }, search_minutes: 3, walk_minutes: 2, walk_m: 200, arrive_at_s: 36000,
  }
  const orders = { A: { id: 'A', lat: 55.76, lon: 37.63 } } as Record<string, Order>
  const engineers = { E1: { id: 'E1', transport: 'car' } } as Record<string, Engineer>
  const paths = {
    plan: null,
    legs: { E1: [[[55.75, 37.62], [55.76, 37.63]]] as [number, number][][] },
    detours: {},
    estimated: { E1: [true] },
  }
  const { map, host } = mount(<>
    <Polyline positions={[[55.75, 37.62], [55.76, 37.63]]} className="route-line" />
    <TrailsLayer paths={paths} engineers={engineers} dimmed={() => false} parking={parkingLayerVisits([visit], orders, null)} />
  </>, renderer, 16)

  const svg = host.querySelector('.leaflet-overlay-pane svg.leaflet-zoom-animated')
  expect(svg).not.toBeNull()
  expect(svg!.querySelectorAll('path')).toHaveLength(3)
  expect(svg!.querySelector('.route-line')).not.toBeNull()
  expect(svg!.querySelector('.parking-walk')).not.toBeNull()
  const renderers = new Set<L.Renderer>()
  map.eachLayer((layer) => {
    if (layer instanceof L.Polyline) {
      renderers.add(map.getRenderer(layer))
    }
  })
  expect([...renderers]).toEqual([renderer])
})
