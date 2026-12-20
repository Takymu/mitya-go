// @vitest-environment jsdom
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it } from 'vitest'
import { MapContainer, Marker } from 'react-leaflet'

import { trailMarkerIcon } from '../src/map/trailIcons'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

const mounted: ReturnType<typeof createRoot>[] = []
afterEach(() => {
  mounted.splice(0).forEach((root) => act(() => root.unmount()))
})

it('provides a quiet glyph with a focusable target and a full selected state', async () => {
  const icon = trailMarkerIcon('car', 0, 'red')
  const selected = trailMarkerIcon('car', 0, 'red', true)
  expect(icon.options.iconSize).toEqual([24, 24])
  expect(icon.options.className).not.toContain('trail-icon-active')
  expect(selected.options.className).toContain('trail-icon-active')

  const container = document.createElement('div')
  document.body.append(container)
  const root = createRoot(container)
  mounted.push(root)
  await act(async () => {
    root.render(createElement(MapContainer, { center: [55.75, 37.62], zoom: 10 },
      createElement(Marker, { position: [55.75, 37.62], icon, title: 'Машина' })))
  })

  const marker = container.querySelector('.trail-icon-wrap')
  expect(marker?.getAttribute('role')).toBe('button')
  expect(marker?.getAttribute('tabindex')).toBe('0')
  expect(marker?.getAttribute('title')).toBe('Машина')

  container.remove()
})
