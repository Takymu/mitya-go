// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'
import { DataContext } from '../src/data/hooks'
import { createDataStore, kernelTransport } from '../src/data/store'
import type { LatLon } from '../src/geo'
import { publicTripSegments, usePublicTrips } from '../src/map/usePublicTrips'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

it('keeps evaluated geometry and its estimate flags while transit details are pending', () => {
  const fallback: LatLon[][] = [[[55.7, 37.6], [55.71, 37.61]], [[55.705, 37.605], [55.72, 37.62]]]

  expect(publicTripSegments(undefined, fallback, [false, true])).toEqual([
    { mode: 'public', path: fallback[0], estimated: false },
    { mode: 'public', path: fallback[1], estimated: true },
  ])
  expect(publicTripSegments({ trips: [[]] }, fallback, [false, true])).toHaveLength(2)
})

it('continues later transit batches after a stalled request reaches its deadline', async () => {
  vi.useFakeTimers()
  const line: LatLon[] = [[55.7, 37.6], [55.71, 37.61]]
  const query = vi.fn()
    .mockImplementationOnce(() => new Promise(() => {}))
    .mockResolvedValue({ trips: [[{ mode: 'bus', path: line }]] })
  const store = createDataStore({ ...kernelTransport, query: query as typeof kernelTransport.query })
  const host = document.createElement('div')
  const root = createRoot(host)
  function Probe() {
    const shifted = (by: number): LatLon[] => line.map(([lat, lon]) => [lat + by, lon])
    return <span>{JSON.stringify(usePublicTrips({ E1: [line], E2: [shifted(0.01)], E3: [shifted(0.02)] }, 'day', 'plan'))}</span>
  }
  try {
    await act(async () => root.render(<DataContext.Provider value={store}><Probe /></DataContext.Provider>))
    expect(query).toHaveBeenCalledTimes(2)
    await act(async () => { await vi.advanceTimersByTimeAsync(15_000) })

    expect(query).toHaveBeenCalledTimes(3)
    expect(JSON.parse(host.textContent!).E3.trips[0][0].mode).toBe('bus')
    expect(JSON.parse(host.textContent!).E1.trips).toEqual([[]])
  } finally {
    await act(async () => root.unmount())
    vi.useRealTimers()
  }
})

it('asks the server once for the same trip from several maps', async () => {
  const line: LatLon[] = [[55.6, 37.5], [55.61, 37.51]]
  const query = vi.fn().mockResolvedValue({ trips: [[{ mode: 'bus', path: line }]] })
  const store = createDataStore({ ...kernelTransport, query: query as typeof kernelTransport.query })
  const host = document.createElement('div')
  const root = createRoot(host)
  function Probe() {
    usePublicTrips({ E9: [line] }, 'day-shared', 'plan')
    usePublicTrips({ E9: [line] }, 'day-shared', 'plan')
    return null
  }
  await act(async () => root.render(<DataContext.Provider value={store}><Probe /></DataContext.Provider>))
  await act(async () => root.unmount())

  expect(query).toHaveBeenCalledTimes(1)
})
