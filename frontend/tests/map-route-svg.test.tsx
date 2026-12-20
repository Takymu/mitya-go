// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it } from 'vitest'
import { MapContainer, Polyline } from 'react-leaflet'
import type L from 'leaflet'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

const mounted: ReturnType<typeof createRoot>[] = []
afterEach(() => {
  mounted.splice(0).forEach((root) => act(() => root.unmount()))
})

it('keeps route geometry as SVG through a zoom change', async () => {
  const mapView = readFileSync(resolve(process.cwd(), 'src/components/MapView.tsx'), 'utf8')
  expect(mapView).not.toMatch(/preferCanvas|L\.canvas\(/)

  const container = document.createElement('div')
  document.body.append(container)
  const root = createRoot(container)
  mounted.push(root)
  const instances: L.Map[] = []

  await act(async () => {
    root.render(createElement(MapContainer, { center: [55.75, 37.62], zoom: 10, ref: (map) => { if (map) instances.push(map) } },
      createElement(Polyline, { positions: [[55.75, 37.62], [55.76, 37.63]] })))
  })

  expect(container.querySelector('.leaflet-overlay-pane svg path')).not.toBeNull()
  expect(container.querySelector('.leaflet-overlay-pane canvas')).toBeNull()
  await act(async () => { instances[0].setZoom(11, { animate: false }) })
  expect(container.querySelector('.leaflet-overlay-pane svg path')).not.toBeNull()
  expect(container.querySelector('.leaflet-overlay-pane canvas')).toBeNull()

  container.remove()
})
