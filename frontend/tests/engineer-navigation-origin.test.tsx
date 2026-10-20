// @vitest-environment jsdom
import { act, type ReactNode } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'
import { fixture } from '../src/data/fixture-transport'
import { dayRows } from '../src/plugins/engineer-app/engineer-day'
import { EngineerNavigation } from '../src/plugins/engineer-app/EngineerNavigation'

const data = vi.hoisted(() => ({ paths: null as unknown, routes: null as unknown }))
vi.mock('../src/data/hooks', async (load) => ({ ...await load<object>(), usePluginQuery: () => ({ data: data.paths, state: 'ready' }) }))
vi.mock('../src/map/useParking', () => ({ useParking: () => ({ data: null }) }))
vi.mock('../src/map/usePublicTrips', async (load) => ({
  ...await load<object>(),
  usePublicTrips: (routes: unknown) => { data.routes = routes; return {} },
}))
vi.mock('react-leaflet', () => ({
  MapContainer: ({ children }: { children: ReactNode }) => <div>{children}</div>,
  TileLayer: () => null,
  Marker: () => null,
  Polyline: () => null,
  Tooltip: () => null,
  useMap: () => ({ invalidateSize: vi.fn(), fitBounds: vi.fn(), getContainer: () => document.body }),
  useMapEvents: () => null,
}))

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

it('opens external directions from the device instead of the planned start', async () => {
  const view = fixture('kernel.plan')
  const engineer = view.engineers.find((item) => view.routes[item.id]?.visits.length)!
  const rows = dayRows(view.routes[engineer.id], view.orders, undefined, {})
  data.paths = fixture('kernel.paths')
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  try {
    await act(async () => root.render(<EngineerNavigation view={view} engineer={engineer} rows={rows} current={0} onBack={vi.fn()} />))
    const url = new URL(host.querySelector<HTMLAnchorElement>('.ea-nav-external')!.href)

    expect(url.searchParams.get('rtext')).toBe(`~${rows[0].order!.point!.lat},${rows[0].order!.point!.lon}`)
  } finally {
    await act(async () => root.unmount())
    host.remove()
  }
})
