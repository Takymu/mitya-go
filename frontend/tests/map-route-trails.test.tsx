// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import L from 'leaflet'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { MapControls, useRouteTrails } from '../src/components/MapControls'
import { TrailLegend } from '../src/map/TrailLegend'
import type { Workspace } from '../src/shell/editor-context'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

const map = {
  getZoom: () => 10,
  getMaxZoom: () => 19,
  getMinZoom: () => 1,
  getSize: () => L.point(600, 400),
  containerPointToLatLng: () => L.latLng(55.75, 37.62),
  distance: () => 1000,
  on: vi.fn(),
  off: vi.fn(),
  zoomIn: vi.fn(),
  zoomOut: vi.fn(),
  fitBounds: vi.fn(),
} as unknown as L.Map
const bounds = L.latLngBounds([55, 37], [56, 38])

let host: HTMLDivElement | null = null
let root: Root | null = null

function Controls({ workspace }: { workspace: Workspace }) {
  const [routesVisible, onRoutesVisible] = useRouteTrails(workspace)
  return <MapControls map={map} bounds={bounds} office={null} colorMode="engineer" onColorMode={() => undefined} routesVisible={routesVisible} onRoutesVisible={onRoutesVisible}>
    {routesVisible && <TrailLegend />}
  </MapControls>
}

function render(workspace: Workspace) {
  if (!host) {
    host = document.createElement('div')
    document.body.append(host)
    root = createRoot(host)
  }
  act(() => root!.render(<Controls workspace={workspace} />))
  return host
}

afterEach(() => {
  act(() => root?.unmount())
  root = null
  host?.remove()
  host = null
  localStorage.clear()
  vi.clearAllMocks()
})

describe('map controls', () => {
  it.each(['planning', 'day'] as const)('keeps the %s trail legend inside the collapsible layers menu', (workspace) => {
    const view = render(workspace)
    const layers = () => view.querySelector<HTMLButtonElement>('[aria-label="Слои"]')!
    expect(view.querySelector('.trail-legend')).toBeNull()
    expect(layers().getAttribute('aria-expanded')).toBe('false')

    act(() => layers().click())
    expect(layers().getAttribute('aria-expanded')).toBe('true')
    expect(view.querySelector('.mp-layer-menu .trail-legend li > span:last-child')?.textContent).toBe('Пешком')

    act(() => layers().click())
    expect(view.querySelector('.trail-legend')).toBeNull()

    act(() => layers().click())
    view.querySelector<HTMLInputElement>('.mp-layer-toggle input')!.focus()
    act(() => window.dispatchEvent(new KeyboardEvent('keydown', { code: 'Escape' })))
    expect(view.querySelector('.trail-legend')).toBeNull()
    expect(layers().getAttribute('aria-expanded')).toBe('false')
    expect(document.activeElement).toBe(layers())
  })

  it('toggles route trails and remembers the choice in each workspace', () => {
    const view = render('planning')
    act(() => view.querySelector<HTMLButtonElement>('[aria-label="Слои"]')!.click())
    const checkbox = () => view.querySelector<HTMLInputElement>('.mp-layer-toggle input')!
    expect(checkbox().checked).toBe(true)

    act(() => checkbox().click())
    expect(checkbox().checked).toBe(false)
    expect(localStorage.getItem('map:route-trails:planning')).toBe('false')

    render('day')
    expect(checkbox().checked).toBe(true)
    act(() => checkbox().click())
    expect(localStorage.getItem('map:route-trails:day')).toBe('false')

    render('planning')
    expect(checkbox().checked).toBe(false)
    act(() => root!.unmount())
    root = createRoot(view)
    render('day')
    act(() => view.querySelector<HTMLButtonElement>('[aria-label="Слои"]')!.click())
    expect(checkbox().checked).toBe(false)
  })

})
