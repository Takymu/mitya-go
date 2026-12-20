// @vitest-environment jsdom
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import { DataContext } from '../src/data/hooks'
import { createDataStore, kernelTransport } from '../src/data/store'
import type { LatLon } from '../src/geo'
import { publicTripSegments, usePublicTrips, type TripAnswer } from '../src/map/usePublicTrips'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

const mounted: ReturnType<typeof createRoot>[] = []
afterEach(() => {
  mounted.splice(0).forEach((root) => act(() => root.unmount()))
})

it('uses only returned walk and ride paths, with an existing path for a missing leg', () => {
  const answer: TripAnswer = { trips: [
    [
      { mode: 'walk', path: [[1, 1], [1, 2]] },
      { mode: 'bus', path: [[1, 2], [1, 3]] },
    ],
    [],
    [],
  ] }
  expect(publicTripSegments(answer, [[], [[2, 1], [2, 2]]], [false, true])).toEqual([
    { mode: 'foot', path: [[1, 1], [1, 2]], estimated: false },
    { mode: 'public', path: [[1, 2], [1, 3]], estimated: false },
    { mode: 'public', path: [[2, 1], [2, 2]], estimated: true },
  ])
})

it('keeps estimated walk and ride legs distinct from successful road and rail shapes', () => {
  const path: LatLon[] = [[1, 1], [2, 2]]
  expect(publicTripSegments({ trips: [[
    { mode: 'walk', path, estimated: true, path_source: 'estimated' },
    { mode: 'bus', path, estimated: true, path_source: 'estimated' },
    { mode: 'tram', path, estimated: false, path_source: 'road' },
    { mode: 'metro', path, estimated: false, path_source: 'line' },
  ]] }, [], []).map((segment) => segment.estimated)).toEqual([true, true, false, false])
})

it('ignores an old trip response after the route changes', async () => {
  const pending: Array<(answer: TripAnswer) => void> = []
  const query = vi.fn(() => new Promise<TripAnswer>((resolve) => pending.push(resolve)))
  const store = createDataStore({ ...kernelTransport, query: query as typeof kernelTransport.query })
  const container = document.createElement('div')
  document.body.append(container)
  const root = createRoot(container)
  mounted.push(root)
  const first: Record<string, LatLon[][]> = { E1: [[[1, 1], [1, 2]]] }
  const second: Record<string, LatLon[][]> = { E1: [[[2, 1], [2, 2]]] }
  const Probe = ({ routes }: { routes: Record<string, LatLon[][]> }) =>
    createElement('span', null, JSON.stringify(usePublicTrips(routes, 'day', 'plan')))

  await act(async () => { root.render(createElement(DataContext.Provider, { value: store }, createElement(Probe, { routes: first }))) })
  await act(async () => { root.render(createElement(DataContext.Provider, { value: store }, createElement(Probe, { routes: second }))) })
  expect(query).toHaveBeenCalledWith('travel-transit.trip', { points: second.E1[0], day_id: 'day', plan_id: 'plan' })

  await act(async () => { pending[0]({ trips: [[{ mode: 'walk', path: first.E1[0] }]] }) })
  expect(container.textContent).toBe('{}')
  await act(async () => { pending[1]({ trips: [[{ mode: 'bus', path: second.E1[0] }]] }) })
  expect(container.textContent).toContain('"mode":"bus"')
  expect(container.textContent).not.toContain('"mode":"walk"')

  container.remove()
})
