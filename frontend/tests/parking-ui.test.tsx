// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import L from 'leaflet'
import { MapContainer } from 'react-leaflet'
import { afterEach, expect, it, vi } from 'vitest'

import { DataContext } from '../src/data/hooks'
import { fixture } from '../src/data/fixture-transport'
import { kernelDisplay } from '../src/data/kernel-display'
import { createDataStore, kernelTransport } from '../src/data/store'
import { setLang } from '../src/i18n/i18n'
import { Inspector } from '../src/inspector/Inspector'
import { parkingLayerVisits } from '../src/map/trailLayer'
import { TrailLegend } from '../src/map/TrailLegend'
import { TrailsLayer } from '../src/map/TrailsLayer'
import type { ParkingVisit } from '../src/map/useParking'
import { EditorContext, type EditorContextValue } from '../src/shell/editor-context'
import type { PathsView } from '../src/kernel/types'
import type { Engineer, Order } from '../src/types'

vi.mock('../src/components/useJobCandidates', () => ({ useJobCandidates: () => ({
  rows: { state: 'ready' }, list: [], feasible: [], blocked: [], pending: null,
  result: null, active: null, picked: null, rowError: null,
}) }))
vi.mock('../src/components/KernelFactors', () => ({ KernelFactors: () => null }))
vi.mock('../src/components/Stage2Details', () => ({ OrderDetails: () => null }))

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
Element.prototype.scrollIntoView = vi.fn()

let root: Root | null = null
let host: HTMLDivElement | null = null

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
})

function mount() {
  setLang('ru')
  host = document.createElement('div')
  document.documentElement.style.setProperty('--parking-stop-clearance', '32px')
  document.documentElement.style.setProperty('--parking-door-offset', '32px')
  document.body.append(host)
  root = createRoot(host)
  return host
}

const visit: ParkingVisit = {
  engineer_id: 'E1', order_id: 'A', kind: 'street',
  spot: { lat: 55.75, lon: 37.62 }, search_minutes: 3, walk_minutes: 2, walk_m: 200, arrive_at_s: 36000,
  actual: { spot: { lat: 55.751, lon: 37.621 }, tried: [{ lat: 55.75, lon: 37.62 }], search_minutes: 5, walk_minutes: 3 },
}
const orders = { A: { id: 'A', lat: 55.75, lon: 37.62 } } as Record<string, Order>
const engineers = { E1: { id: 'E1', transport: 'car' } } as Record<string, Engineer>
const paths: PathsView = { plan: null, legs: { E1: [[[55.75, 37.60], [55.751, 37.61], [55.75, 37.62]]] }, detours: {}, estimated: {} }

it('shows street parking only at street zoom with hover and keyboard details', async () => {
  const box = mount()
  let map: L.Map | null = null
  const show = (atS: number | null) => <><TrailLegend /><MapContainer center={[55.75, 37.62]} zoom={15} ref={(value) => { map = value }} renderer={L.svg()}>
    <TrailsLayer paths={paths} engineers={engineers} dimmed={() => false} parking={parkingLayerVisits([visit], orders, atS)} />
  </MapContainer></>
  await act(async () => { root!.render(show(null)) })
  expect(box.querySelector('.parking-marker')).toBeNull()
  expect(box.querySelector('.parking-walk')).toBeNull()
  expect(box.querySelectorAll('.trail-legend li')).toHaveLength(7)
  expect(box.querySelector('.trail-legend .lucide-square-parking')).not.toBeNull()

  await act(async () => { map!.setZoom(16, { animate: false }) })
  const marker = box.querySelector<HTMLElement>('.parking-icon-wrap')!
  expect(marker).not.toBeNull()
  expect(marker.getAttribute('tabindex')).toBe('0')
  expect(marker.classList.contains('leaflet-interactive')).toBe(true)
  expect(marker.querySelector('.lucide-square-parking')).not.toBeNull()
  expect(marker.title).toContain('Поиск ~3 мин, пешком 2 мин')
  expect(box.querySelector('.parking-walk')).not.toBeNull()
  await act(async () => { marker.dispatchEvent(new MouseEvent('mouseover', { bubbles: true })) })
  expect(box.querySelector('.leaflet-tooltip')?.textContent).toContain('Место у дома, оценка')
  await act(async () => { marker.dispatchEvent(new MouseEvent('mouseout', { bubbles: true })) })
  expect(box.querySelector('.leaflet-tooltip')).toBeNull()
  await act(async () => { marker.focus() })
  expect(box.querySelector('.leaflet-tooltip')?.textContent).toContain('Поиск ~3 мин, пешком 2 мин')
  expect(marker.hasAttribute('aria-describedby')).toBe(true)
  await act(async () => { marker.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })) })
  expect(box.querySelector('.leaflet-tooltip')).toBeNull()
  await act(async () => { marker.blur() })
  expect(box.querySelector('.leaflet-tooltip')).toBeNull()

  await act(async () => { root!.render(show(35999)) })
  expect(box.querySelector('.parking-marker')).toBeNull()
  await act(async () => { root!.render(show(null)) })
  const planned = box.querySelector<HTMLElement>('.parking-icon-wrap')!
  expect(planned.title).toContain('Место у дома, оценка')
  await act(async () => { root!.render(show(36000)) })
  const actual = box.querySelector<HTMLElement>('.parking-icon-wrap')!
  expect(actual).not.toBe(planned)
  expect(actual.title).toContain('Машина у заявки A. Поиск 5 мин, пешком 3 мин')
  expect(actual.title).not.toContain('оценка')
  expect(actual.title).not.toContain('~')
  expect(box.querySelector('.parking-tried')).toBeNull()
  await act(async () => { actual.focus() })
  expect(box.querySelector('.leaflet-tooltip')?.textContent).not.toContain('оценка')
  await act(async () => { map!.setZoom(15, { animate: false }) })
  expect(box.querySelector('.parking-marker')).toBeNull()
  expect(box.querySelector('.parking-walk')).toBeNull()
})

it('keeps a stop interactive area clear when an actual sample remains at the door', async () => {
  const box = mount()
  const atDoor = { ...visit, actual: { ...visit.actual!, spot: visit.spot } }
  await act(async () => { root!.render(<MapContainer center={[55.75, 37.62]} zoom={18} renderer={L.svg()}>
    <TrailsLayer paths={paths} engineers={engineers} dimmed={() => false} parking={parkingLayerVisits([atDoor], orders, 36000)} />
  </MapContainer>) })
  const marker = box.querySelector<HTMLElement>('.parking-at-door')!
  expect(marker).not.toBeNull()
  expect(marker.title).toContain('Поиск 5 мин, пешком 3 мин')
  expect(box.querySelector('.parking-walk')).toBeNull()
})

it('reads parking at the plan basis and shows its minutes in the order inspector', async () => {
  const box = mount()
  const raw = fixture('kernel.plan')
  raw.plan!.planned_from = 540
  const { plan, scenario } = kernelDisplay(raw, null)!
  const stop = plan.routes.find((route) => route.stops.length)!.stops[0]
  const query = vi.fn(async <T,>(name: string) => {
    if (name === 'kernel.plan') return raw as T
    if (name === 'parking.plan') return { visits: [{ ...visit, order_id: stop.order_id }] } as T
    throw new Error(`unexpected query ${name}`)
  })
  const store = createDataStore({ ...kernelTransport, query })
  const editor = {
    workspace: 'planning', dayId: raw.day.id, kernelDayId: raw.day.id,
    view: { workspaceScenario: scenario, workspacePlan: plan }, plan,
    selection: { orders: [stop.order_id], engineers: [] }, changes: {},
    map: {}, actions: {}, kernel: { enabled: (id: string) => id === 'parking' },
    selectOrder: () => undefined, selectEngineer: () => undefined,
    busy: false, now: null,
  } as unknown as EditorContextValue
  await act(async () => { root!.render(<DataContext.Provider value={store}><EditorContext.Provider value={editor}><Inspector /></EditorContext.Provider></DataContext.Provider>) })
  expect(query).toHaveBeenCalledWith('parking.plan', { day_id: raw.day.id, plan_id: plan.id, at: 540 })
  expect(box.textContent).toContain('Парковка: поиск ~3 мин, пешком 2 мин')
})
