// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'
import { MapZoom } from '../src/map/MapZoom'

const state = vi.hoisted(() => ({ map: null as unknown }))
vi.mock('react-leaflet', () => ({ useMap: () => state.map }))
Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

it('leaves non-scaling SVG stroke widths unchanged during a zoom', () => {
  const container = document.createElement('div')
  container.innerHTML = '<div class="leaflet-overlay-pane"><svg class="leaflet-zoom-animated" style="transform:matrix(2,0,0,2,0,0)"><path stroke-width="4" style="stroke-width:4px;vector-effect:non-scaling-stroke" /></svg></div>'
  const handlers: Record<string, () => void> = {}
  state.map = {
    getContainer: () => container,
    getZoom: () => 10,
    on: (name: string, handler: () => void) => { handlers[name] = handler },
    off: vi.fn(),
    scrollWheelZoom: { disable: vi.fn(), enable: vi.fn() },
  }
  vi.stubGlobal('DOMMatrixReadOnly', class { a = 2 })
  const root = createRoot(document.createElement('div'))
  try {
    act(() => root.render(<MapZoom />))
    handlers.zoom?.()

    expect(container.querySelector('path')!.style.strokeWidth).toBe('4px')
  } finally {
    act(() => root.unmount())
    vi.unstubAllGlobals()
  }
})
