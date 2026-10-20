// @vitest-environment jsdom
import { act, StrictMode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import L from 'leaflet'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { MapControls } from '../src/components/MapControls'
import { tr } from '../src/i18n/i18n'
import { query } from '../src/kernel/client'
import type { PluginStatus } from '../src/kernel/types'
import { kernelOf } from '../src/kernel/useKernel'
import reachability from '../src/plugins/reachability'
import ReachabilityLayer from '../src/plugins/reachability/ReachabilityLayer'
import { ZONE_QUERY, ZONE_TOOL } from '../src/plugins/reachability/reachability'
import { SlotContextProvider } from '../src/slots/Slot'
import type { SlotProps } from '../src/slots/types'
import { registerToolHotkeys } from '../src/tools/builtin-tools'
import { SELECT_TOOL, setActiveTool } from '../src/tools/registry'
import statuses from './fixtures/kernel/plugins.json'

vi.mock('../src/kernel/client', async (importOriginal) => ({
  ...await importOriginal<typeof import('../src/kernel/client')>(), query: vi.fn(),
}))
vi.mock('../src/colors', async (importOriginal) => ({
  ...await importOriginal<typeof import('../src/colors')>(), useEngineerColor: () => () => 'var(--signal)',
}))
vi.mock('../src/data/hooks', async (importOriginal) => ({
  ...await importOriginal<typeof import('../src/data/hooks')>(),
  usePlanView: () => ({ data: { orders: [{ id: 'o1', point: { lat: 55.76, lon: 37.62 } }] } }),
}))
vi.mock('react-leaflet', () => ({
  Polygon: ({ positions }: { positions: unknown }) => <output data-zone-polygon={JSON.stringify(positions)} />,
  CircleMarker: ({ center }: { center: unknown }) => <output data-zone-order={JSON.stringify(center)} />,
}))

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

const props: SlotProps = {
  dayId: 'd1', planId: 'p1', planVersion: 1, at: 600,
  selection: { engineers: ['e1'], orders: [] }, workspace: 'planning',
}
const polygon = [[55.75, 37.6], [55.76, 37.61], [55.75, 37.62]]
const answer = { engineer_id: 'e1', isochrone: polygon, orders: [{ order_id: 'o1', minutes: 10 }] }
const kernel = kernelOf({ state: 'on', plugins: statuses as unknown as PluginStatus[] })
const map = {
  getZoom: () => 10, getMaxZoom: () => 19, getMinZoom: () => 1,
  getSize: () => L.point(600, 400), containerPointToLatLng: () => L.latLng(55.75, 37.62),
  distance: () => 1000, on: vi.fn(), off: vi.fn(),
} as unknown as L.Map

let host: HTMLDivElement
let root: Root
let releaseKeys: () => void

function render(value = props, enabled = true) {
  const current = enabled ? kernel : kernelOf({ state: 'on', plugins: [] })
  act(() => root.render(
    <StrictMode>
    <SlotContextProvider value={value} kernel={current} plugins={[reachability]}>
      <MapControls map={map} bounds={null} office={null} colorMode="engineer" onColorMode={() => undefined} routesVisible onRoutesVisible={() => undefined} />
      {enabled && <ReachabilityLayer {...value} />}
    </SlotContextProvider>
    </StrictMode>,
  ))
}

function zoneToggle() {
  return [...host.querySelectorAll('label')].find((label) => label.textContent === tr('ui.time.zone'))?.querySelector('input') ?? null
}

beforeEach(() => {
  vi.useFakeTimers()
  vi.mocked(query).mockResolvedValue(answer)
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  releaseKeys = registerToolHotkeys(reachability.tools ?? [])
})

afterEach(() => {
  act(() => root.unmount())
  setActiveTool(SELECT_TOOL)
  releaseKeys()
  host.remove()
  vi.useRealTimers()
  vi.clearAllMocks()
})

describe('reachability map layer', () => {
  it('queries when the tool is active before the layer mounts', async () => {
    setActiveTool(ZONE_TOOL)
    render()
    await act(async () => { await vi.advanceTimersByTimeAsync(0) })
    expect(query).toHaveBeenCalledWith(ZONE_QUERY, { day_id: 'd1', plan_id: 'p1', at: 600, engineer_id: 'e1' })
    expect(host.querySelector('[data-zone-polygon]')).not.toBeNull()
  })

  it('shares the layers checkbox and Z tool, queries the selected engineer and follows the cursor', async () => {
    render()
    expect(query).not.toHaveBeenCalled()
    act(() => host.querySelector<HTMLButtonElement>(`[aria-label="${tr('ui.map.layers')}"]`)!.click())
    expect(zoneToggle()?.checked).toBe(false)

    await act(async () => {
      zoneToggle()!.click()
      await vi.advanceTimersByTimeAsync(0)
    })
    expect(zoneToggle()?.checked).toBe(true)
    expect(query).toHaveBeenLastCalledWith(ZONE_QUERY, { day_id: 'd1', plan_id: 'p1', at: 600, engineer_id: 'e1' })
    expect(host.querySelector('[data-zone-polygon]')?.getAttribute('data-zone-polygon')).toBe(JSON.stringify(polygon))
    expect(host.querySelector('[data-zone-order]')?.getAttribute('data-zone-order')).toBe(JSON.stringify([55.76, 37.62]))
    expect(host.querySelector('[role="status"]')?.textContent).toContain(tr('ui.time.zone.orders', { count: 1 }))

    render({ ...props, at: 660 })
    await act(async () => { await vi.advanceTimersByTimeAsync(250) })
    expect(query).toHaveBeenLastCalledWith(ZONE_QUERY, { day_id: 'd1', plan_id: 'p1', at: 660, engineer_id: 'e1' })

    act(() => zoneToggle()!.click())
    expect(zoneToggle()?.checked).toBe(false)
    expect(host.querySelector('[data-zone-polygon]')).toBeNull()

    act(() => window.dispatchEvent(new KeyboardEvent('keydown', { code: 'KeyZ', key: 'я', cancelable: true })))
    expect(zoneToggle()?.checked).toBe(true)
    await act(async () => { await vi.advanceTimersByTimeAsync(250) })
    expect(host.querySelector('[data-zone-polygon]')).not.toBeNull()
  })

  it('offers the layer only for an enabled plugin in planning and day workspaces', () => {
    render(props, false)
    act(() => host.querySelector<HTMLButtonElement>(`[aria-label="${tr('ui.map.layers')}"]`)!.click())
    expect(zoneToggle()).toBeNull()

    render({ ...props, workspace: 'day' })
    expect(zoneToggle()).not.toBeNull()
    render({ ...props, workspace: 'analysis' })
    expect(zoneToggle()).toBeNull()
  })
})
