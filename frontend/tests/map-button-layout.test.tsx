// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import L from 'leaflet'
import { expect, it, vi } from 'vitest'

import { MapControls } from '../src/components/MapControls'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

it('gives every map action the same button shape and keeps related actions together', () => {
  const zoomIn = vi.fn()
  const zoomOut = vi.fn()
  const fitBounds = vi.fn()
  const map = {
    getZoom: () => 10,
    getMaxZoom: () => 19,
    getMinZoom: () => 1,
    getSize: () => L.point(600, 400),
    containerPointToLatLng: () => L.latLng(55.75, 37.62),
    distance: () => 1000,
    on: vi.fn(),
    off: vi.fn(),
    zoomIn,
    zoomOut,
    fitBounds,
  } as unknown as L.Map
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)

  try {
    act(() => root.render(<MapControls map={map} bounds={L.latLngBounds([55, 37], [56, 38])} office={[55.75, 37.62]} colorMode="engineer" onColorMode={() => undefined} routesVisible onRoutesVisible={() => undefined} />))
    const buttons = [...host.querySelectorAll<HTMLButtonElement>('.mp-btn')]
    expect(buttons.map((button) => button.getAttribute('aria-label'))).toEqual(['Слои', 'Приблизить', 'Отдалить', 'Показать все заявки', 'К офису'])
    expect(host.querySelector('.mp-zoom')?.querySelectorAll('.mp-btn')).toHaveLength(2)
    expect(host.querySelector('.mp-bottom .mp-group')?.querySelectorAll('.mp-btn')).toHaveLength(2)
    act(() => buttons[1].click())
    act(() => buttons[2].click())
    act(() => buttons[3].click())
    expect(zoomIn).toHaveBeenCalledOnce()
    expect(zoomOut).toHaveBeenCalledOnce()
    expect(fitBounds).toHaveBeenCalledOnce()

    const css = readFileSync(resolve(process.cwd(), 'src/map-controls.css'), 'utf8')
    expect(css).toContain('--map-btn: var(--control-l)')
    expect(css).toMatch(/\.sh-map > \.sh-view-max\s*\{[^}]*width: var\(--map-btn\);[^}]*height: var\(--map-btn\)/s)
  } finally {
    act(() => root.unmount())
    host.remove()
  }
})
