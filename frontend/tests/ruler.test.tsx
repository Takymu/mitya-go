// @vitest-environment jsdom
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import L from 'leaflet'
import { MapContainer } from 'react-leaflet'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import { currentTranslator } from '../src/i18n/i18n'
import { RulerLayer, formatRulerDistance } from '../src/tools/RulerLayer'
import { registerTool, SELECT_TOOL, setActiveTool } from '../src/tools/registry'
import { addRulerPoint, currentRuler, finishRuler, resetRuler, rulerKm, settleRuler } from '../src/tools/ruler-store'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

const first = { lat: 55.75, lon: 37.6 }
const second = { lat: 55.76, lon: 37.6 }
const third = { lat: 55.77, lon: 37.62 }
let root: ReturnType<typeof createRoot> | null = null
let container: HTMLDivElement
let map: L.Map
let release: () => void

beforeEach(() => {
  resetRuler()
  release = registerTool({ id: 'ruler', title: 'Ruler', icon: null, cursor: 'crosshair', workspaces: ['planning', 'day'] })
  setActiveTool('ruler')
  container = document.createElement('div')
  document.body.append(container)
  document.documentElement.style.setProperty('--space-3', '8px')
})

afterEach(() => {
  act(() => root?.unmount())
  root = null
  setActiveTool(SELECT_TOOL)
  release()
  resetRuler()
  container.remove()
  document.documentElement.style.removeProperty('--space-3')
})

async function mount() {
  root = createRoot(container)
  await act(async () => {
    root?.render(createElement(MapContainer, { center: [first.lat, first.lon], zoom: 12, ref: (instance) => { if (instance) map = instance } }, createElement(RulerLayer)))
  })
}

function press(key: string, target: EventTarget = window) {
  target.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true }))
}

function button(key: string): HTMLButtonElement {
  const label = currentTranslator()(key)
  const found = [...container.querySelectorAll<HTMLButtonElement>('button')].find((candidate) => candidate.getAttribute('aria-label') === label)
  if (!found) {
    throw new Error(`Missing ruler button: ${key}`)
  }
  return found
}

describe('ruler', () => {
  it('keeps finished measurements and settles only useful drafts', () => {
    addRulerPoint(first)
    settleRuler()
    expect(currentRuler().draft).toBeNull()
    expect(currentRuler().measurements).toHaveLength(0)

    addRulerPoint(first)
    addRulerPoint(second)
    settleRuler()
    addRulerPoint(second)
    addRulerPoint(third)
    finishRuler()

    expect(currentRuler().measurements).toHaveLength(2)
    expect(rulerKm(currentRuler().measurements[0].points)).toBeCloseTo(1.112, 3)
  })

  it('formats meters, kilometers and long distances without excessive decimals', () => {
    const t = currentTranslator()
    expect(formatRulerDistance(0.125, t)).toBe(t('ui.map.ruler.meters', { value: '125' }))
    expect(formatRulerDistance(12.345, t)).toBe(t('ui.map.ruler.kilometers', { value: '12,3' }))
  })

  it('previews the cursor leg, removes the last point and finishes with Enter', async () => {
    await mount()
    await act(async () => { addRulerPoint(first); addRulerPoint(second) })
    expect(button('ui.map.ruler.finish').disabled).toBe(false)
    await act(async () => { map.fire('mousemove', { latlng: L.latLng(third.lat, third.lon) }) })
    expect(container.querySelector('.rl-preview')).not.toBeNull()
    await act(async () => { press('Backspace') })
    expect(currentRuler().draft?.points).toEqual([first])
    expect(button('ui.map.ruler.finish').disabled).toBe(true)
    await act(async () => { addRulerPoint(second); press('Enter') })
    expect(currentRuler().draft).toBeNull()
    expect(currentRuler().measurements).toHaveLength(1)
    expect(container.querySelector('.rl-preview')).toBeNull()
    expect(container.querySelector('.rl-total')?.textContent).toBe(formatRulerDistance(rulerKm([first, second]), currentTranslator()))
  })

  it('closes at the first point and updates completed geometry during a vertex drag', async () => {
    await mount()
    await act(async () => { addRulerPoint(first); addRulerPoint(second); addRulerPoint(third) })
    const start = container.querySelector<HTMLElement>('.rl-vertex')
    await act(async () => { start?.dispatchEvent(new MouseEvent('click', { bubbles: true })) })
    expect(currentRuler().measurements[0].closed).toBe(true)
    expect(container.querySelectorAll('.rl-line')).toHaveLength(3)

    const vertices: L.Marker[] = []
    map.eachLayer((layer) => {
      if (layer instanceof L.Marker && layer.options.draggable) {
        vertices.push(layer)
      }
    })
    await act(async () => { vertices[1].setLatLng([55.78, 37.6]); vertices[1].fire('drag') })
    expect(currentRuler().measurements[0].points[1]).toEqual({ lat: 55.78, lon: 37.6 })
    const points = currentRuler().measurements[0].points
    expect(container.querySelector('.rl-total')?.textContent).toBe(formatRulerDistance(rulerKm([...points, points[0]]), currentTranslator()))
    await act(async () => { press('ArrowRight', vertices[1].getElement() as HTMLElement) })
    expect(currentRuler().measurements[0].points[1].lon).toBeGreaterThan(37.6)
  })

  it('keeps finished measurements through Escape and deletes only the chosen one', async () => {
    await mount()
    await act(async () => { addRulerPoint(first); addRulerPoint(second); finishRuler(); addRulerPoint(third); press('Escape') })
    expect(currentRuler().draft).toBeNull()
    expect(currentRuler().measurements).toHaveLength(1)
    await act(async () => { button('ui.map.ruler.delete').click() })
    expect(currentRuler().measurements).toHaveLength(0)
    expect(container.querySelector('.rl-total')).toBeNull()
  })

  it('does not intercept typing and lets the cancel control discard the draft', async () => {
    await mount()
    let mapClicks = 0
    map.on('click', () => { mapClicks++ })
    await act(async () => { addRulerPoint(first); addRulerPoint(second) })
    const input = document.createElement('input')
    container.append(input)
    await act(async () => { press('Backspace', input); press('Enter', input) })
    expect(currentRuler().draft?.points).toHaveLength(2)
    await act(async () => { button('ui.map.ruler.cancel').click() })
    expect(currentRuler().draft).toBeNull()
    expect(currentRuler().measurements).toHaveLength(0)
    expect(mapClicks).toBe(0)
  })
})
