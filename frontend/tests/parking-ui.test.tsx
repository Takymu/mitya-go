// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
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
  document.body.append(host)
  root = createRoot(host)
  return host
}

const visit: ParkingVisit = {
  engineer_id: 'E1', order_id: 'A', kind: 'street',
  spot: { lat: 55.75, lon: 37.62 }, search_minutes: 3, walk_minutes: 2, arrive_at_s: 36000,
  actual: { spot: { lat: 55.751, lon: 37.621 }, tried: [{ lat: 55.75, lon: 37.62 }], search_minutes: 5, walk_minutes: 3 },
}
const orders = { A: { id: 'A', lat: 55.75, lon: 37.62 } } as Record<string, Order>
const engineers = { E1: { id: 'E1', transport: 'car' } } as Record<string, Engineer>
const paths = { plan: null, legs: {}, detours: {}, estimated: {} }

it('renders parking and a separate walking leg only where their coordinates differ', async () => {
  const box = mount()
  const show = (atS: number | null) => <><TrailLegend /><MapContainer center={[55.75, 37.62]} zoom={13}>
    <TrailsLayer paths={paths} engineers={engineers} dimmed={() => false} parking={parkingLayerVisits([visit], orders, atS)} />
  </MapContainer></>
  await act(async () => { root!.render(show(null)) })
  expect(box.querySelectorAll('.parking-marker')).toHaveLength(1)
  expect(box.querySelector('.parking-marker .lucide-square-parking')).not.toBeNull()
  const marker = box.querySelector('[title="Парковка у заявки A"]')!
  expect(marker.hasAttribute('tabindex')).toBe(false)
  expect(marker.classList.contains('leaflet-interactive')).toBe(false)
  expect(box.querySelector('.parking-walk')).toBeNull()
  expect(box.querySelectorAll('.trail-legend li')).toHaveLength(7)
  expect(box.querySelector('.trail-legend')?.textContent).toContain('Парковка')

  await act(async () => { root!.render(show(35999)) })
  expect(box.querySelectorAll('.parking-marker')).toHaveLength(0)
  await act(async () => { root!.render(show(36000)) })
  expect(box.querySelectorAll('.parking-marker')).toHaveLength(2)
  expect(box.querySelectorAll('.parking-tried')).toHaveLength(1)
  expect(box.querySelector('.parking-walk')).not.toBeNull()
  expect(box.querySelector('[title="Машина у заявки A"]')).not.toBeNull()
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
