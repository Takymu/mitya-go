// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, describe, expect, it } from 'vitest'
import { MapContainer, Marker } from 'react-leaflet'
import L from 'leaflet'

import { officeIcon } from '../src/components/mapIcons'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

const mounted: ReturnType<typeof createRoot>[] = []
afterEach(() => {
  mounted.splice(0).forEach((root) => act(() => root.unmount()))
})

describe('map place marker accessibility', () => {
  it('keeps the Leaflet marker focusable and gives it its localized place title', async () => {
    const source = readFileSync(resolve(process.cwd(), 'src/components/MapView.tsx'), 'utf8')
    expect(/<Marker(?=[^>]*key=\{`place-)(?=[^>]*title=\{PLACE_TITLE\[place\.kind\]\})[^>]*>/.test(source)).toBe(true)

    const container = document.createElement('div')
    document.body.append(container)
    const root = createRoot(container)
    mounted.push(root)

    await act(async () => {
      root.render(
        createElement(
          MapContainer,
          { center: [55.75, 37.62], zoom: 10 },
          createElement(Marker, { position: [55.75, 37.62], icon: officeIcon, title: 'Офис' }),
        ),
      )
    })

    const marker = container.querySelector('.leaflet-marker-icon')
    expect(marker?.getAttribute('role')).toBe('button')
    expect(marker?.getAttribute('tabindex')).toBe('0')
    expect(marker?.getAttribute('title')).toBe('Офис')

    container.remove()
  })
})
