import { describe, expect, it } from 'vitest'

import { parkingClearOfStops, parkingLayerVisits, parkingPlacement } from '../src/map/trailLayer'
import { parkingWalk, streetParkingWalk } from '../src/map/trailPaths'
import type { ParkingVisit } from '../src/map/useParking'
import { haversineKm, type LatLon } from '../src/geo'
import type { PathsView } from '../src/kernel/types'
import type { Order } from '../src/types'

const parkingVisit: ParkingVisit = {
  engineer_id: 'E1', order_id: 'A', kind: 'street',
  spot: { lat: 55.75, lon: 37.62 }, search_minutes: 3, walk_minutes: 2, walk_m: 200, arrive_at_s: 36000,
  actual: {
    spot: { lat: 55.751, lon: 37.621 },
    tried: [{ lat: 55.75, lon: 37.62 }, { lat: 55.751, lon: 37.621 }],
    search_minutes: 5, walk_minutes: 3,
  },
}

const orders = { A: { id: 'A', lat: 55.75, lon: 37.62 } } as Record<string, Order>

describe('parking trails', () => {
  it('keeps a street spot at the door and does not invent a walking leg', () => {
    const shown = parkingLayerVisits([parkingVisit], orders, null)
    expect(shown[0].spot).toEqual(parkingVisit.spot)
    expect(shown[0].walk).toEqual([])
    expect(shown[0].tried).toEqual([])
    expect(parkingWalk([55.75, 37.62], null)).toEqual([])
    expect(parkingWalk([55.752, 37.622], [55.75, 37.62])).toEqual([[55.752, 37.622], [55.75, 37.62]])
  })

  it('shows the actual spot and failed attempts only after arrival', () => {
    expect(parkingLayerVisits([parkingVisit], orders, 35999)).toEqual([])
    const shown = parkingLayerVisits([parkingVisit], orders, 36000)
    expect(shown[0].spot).toEqual(parkingVisit.actual!.spot)
    expect(shown[0].tried).toEqual([parkingVisit.spot])
    expect(shown[0].walk).toEqual([[55.751, 37.621], [55.75, 37.62]])
  })

  it('requires a reached real visit and an actual parking result', () => {
    expect(parkingLayerVisits([parkingVisit], orders, 40000, new Set())).toEqual([])
    expect(parkingLayerVisits([{ ...parkingVisit, actual: null }], orders, 40000, new Set(['A']))).toEqual([])
    expect(parkingLayerVisits([parkingVisit], orders, 40000, new Set(['A']))).toHaveLength(1)
  })
})

const route: LatLon[] = [[55.75, 37.60], [55.751, 37.61], [55.75, 37.62]]
const paths: PathsView = { plan: null, legs: { E1: [route] }, detours: {}, estimated: {} }

it('places a planned street sign the configured walking distance back on its incoming route', () => {
  const item = parkingLayerVisits([parkingVisit], orders, null)[0]
  const placed = parkingPlacement(item, paths)!
  expect(placed.spot.lon).toBeLessThan(parkingVisit.spot.lon)
  expect(placed.walk.at(-1)).toEqual([55.75, 37.62])
  const distance = placed.walk.slice(1).reduce((sum, point, index) => sum + haversineKm(placed.walk[index], point) * 1000, 0)
  expect(distance).toBeCloseTo(200, 2)
  expect(parkingVisit.spot).toEqual({ lat: 55.75, lon: 37.62 })
})

it('keeps each engineer and repeated address on its own incoming visit leg', () => {
  const other: ParkingVisit = { ...parkingVisit, order_id: 'B' }
  const third: ParkingVisit = { ...parkingVisit, engineer_id: 'E2' }
  const sameAddress = { ...orders, B: { ...orders.A, id: 'B' } }
  const opposite: LatLon[] = [[55.75, 37.65], [55.75, 37.62]]
  const drawn: PathsView = { ...paths, legs: { E1: [route, opposite], E2: [opposite] } }
  const shown = parkingLayerVisits([parkingVisit, other, third], sameAddress, null)
  expect(parkingPlacement(shown[0], drawn)!.spot.lon).toBeLessThan(37.62)
  expect(parkingPlacement(shown[1], drawn)!.spot.lon).toBeGreaterThan(37.62)
  expect(parkingPlacement(shown[2], drawn)!.spot.lon).toBeGreaterThan(37.62)
})

it('omits planned street placement when its incoming route is absent, too short or for another door', () => {
  expect(streetParkingWalk([], [55.75, 37.62], 200)).toEqual([])
  expect(streetParkingWalk([[55.75, 37.62]], [55.75, 37.62], 200)).toEqual([])
  expect(streetParkingWalk(route, [55.76, 37.65], 200)).toEqual([])
  expect(streetParkingWalk(route, [55.75, 37.62], 0)).toEqual([])
})

it('keeps listed lots and actual samples at their original coordinates', () => {
  const lot = parkingLayerVisits([{ ...parkingVisit, kind: 'lot' }], orders, null)[0]
  expect(parkingPlacement(lot, paths)).toBe(lot)
  const actual = parkingLayerVisits([parkingVisit], orders, 36000)[0]
  expect(parkingPlacement(actual, paths)).toBe(actual)
})

it('reserves the complete stop hit area, including a neighbouring stop', () => {
  const project = (point: LatLon): [number, number] => point
  expect(parkingClearOfStops([31, 31], [[0, 0]], project, 32)).toBe(false)
  expect(parkingClearOfStops([40, 0], [[0, 0]], project, 32)).toBe(true)
  expect(parkingClearOfStops([40, 0], [[0, 0], [45, 0]], project, 32)).toBe(false)
  expect(parkingClearOfStops([0, 0], [[0, 0]], project, 32, [32, -32])).toBe(true)
  expect(parkingClearOfStops([0, 0], [[0, 0], [35, -35]], project, 32, [32, -32])).toBe(false)
})
