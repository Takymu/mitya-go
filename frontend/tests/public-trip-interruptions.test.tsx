// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'
import { DataContext } from '../src/data/hooks'
import { createDataStore, kernelTransport } from '../src/data/store'
import type { LatLon } from '../src/geo'
import { usePublicTrips } from '../src/map/usePublicTrips'
import { fixture } from '../src/data/fixture-transport'
import { dayRows } from '../src/plugins/engineer-app/engineer-day'
import { navigationLeg } from '../src/plugins/engineer-app/navigation'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

it('queries the recorded origin after an interrupted public-transport leg', async () => {
  const legs: LatLon[][] = [[[55.7, 37.6], [55.71, 37.61]], [[55.705, 37.605], [55.72, 37.62]]]
  const query = vi.fn(async (_name: string, args: Record<string, unknown>) => ({ trips: [[{ mode: 'bus', path: args.points }]] }))
  const store = createDataStore({ ...kernelTransport, query: query as typeof kernelTransport.query })
  const host = document.createElement('div')
  const root = createRoot(host)
  function Probe() {
    return <span>{JSON.stringify(usePublicTrips({ E1: legs }, 'day', 'plan'))}</span>
  }
  try {
    await act(async () => root.render(<DataContext.Provider value={store}><Probe /></DataContext.Provider>))

    expect(query).toHaveBeenCalledWith('travel-transit.trip', { points: legs[0], day_id: 'day', plan_id: 'plan' })
    expect(query).toHaveBeenCalledWith('travel-transit.trip', { points: legs[1], day_id: 'day', plan_id: 'plan' })
    expect(JSON.parse(host.textContent!).E1.trips).toHaveLength(2)
  } finally {
    await act(async () => root.unmount())
  }
})

it('starts engineer navigation at the evaluated leg origin after an interruption', () => {
  const view = fixture('kernel.plan')
  const engineer = view.engineers.find((item) => view.routes[item.id]?.visits.length)!
  const rows = dayRows(view.routes[engineer.id], view.orders, undefined, {})
  const destination = rows[0].order!.point!
  const origin: LatLon = [destination.lat + 0.001, destination.lon + 0.001]
  const paths = { plan: view.plan, legs: { [engineer.id]: [[origin, [destination.lat, destination.lon] as LatLon]] }, estimated: {}, detours: {} }
  const leg = navigationLeg(rows, 0, engineer, paths, null)!

  expect(leg.origin).toEqual({ lat: origin[0], lon: origin[1], address: '' })
  expect(leg.segments[0].path[0]).toEqual(origin)
})
