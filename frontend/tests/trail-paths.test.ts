import { describe, expect, it } from 'vitest'

import type { LatLon } from '../src/geo'
import { pathsFromPlan } from '../src/map/trailPaths'
import type { Order, Plan, Scenario } from '../src/types'

const office: LatLon = [55.7, 37.7]
const first: LatLon = [55.71, 37.71]
const second: LatLon = [55.72, 37.72]
const turned: LatLon = [55.705, 37.705]

const scenario = {
  office: { lat: office[0], lon: office[1], address: 'Офис' },
  engineers: [{ id: 'E1', name: 'Инженер 01', transport: 'foot', start: { lat: office[0], lon: office[1], address: 'Офис' } }],
} as unknown as Scenario

const orders = {
  A: { id: 'A', lat: first[0], lon: first[1] },
  B: { id: 'B', lat: second[0], lon: second[1] },
} as unknown as Record<string, Order>

const plan = {
  id: 'p1',
  routes: [{
    engineer_id: 'E1',
    stops: [
      { order_id: 'A', travel_path: [office, [55.705, 37.705], first], path_source: 'road' },
      { order_id: 'B', travel_path: [first, second], path_source: 'estimated' },
    ],
    travel_history: [{ finished_at: '09:15', path: [office, turned], source: 'road' }],
  }],
} as unknown as Plan

describe('линии маршрута для следов', () => {
  it('берёт отрезки, признаки оценки и объезды из плана', () => {
    const paths = pathsFromPlan(plan, scenario, orders)

    expect(paths.plan).toEqual({ id: 'p1', version: 0 })
    expect(paths.legs.E1).toHaveLength(2)
    expect(paths.legs.E1[0]).toEqual([office, [55.705, 37.705], first])
    expect(paths.estimated.E1).toEqual([false, true])
    expect(paths.detours.E1).toEqual([
      {
        at_s: 9 * 3600 + 15 * 60,
        point: { lat: turned[0], lon: turned[1], address: '' },
        line: [office, turned],
        estimated: false,
      },
    ])
  })

  it('оставляет оценку у пройденного объезда из истории', () => {
    const estimatedPlan = {
      id: 'p3',
      routes: [{
        engineer_id: 'E1',
        stops: [],
        travel_history: [{ finished_at: '09:15', path: [office, turned], source: 'estimated' }],
      }],
    } as unknown as Plan

    const paths = pathsFromPlan(estimatedPlan, scenario, orders)

    expect(paths.detours.E1?.[0].estimated).toBe(true)
  })

  it('берёт линии из загруженной дорожной геометрии вместо прямых плана', () => {
    const stale = {
      id: 'p4',
      routes: [{
        engineer_id: 'E1',
        stops: [{ order_id: 'A', travel_path: [office, first], path_source: 'estimated' }],
        travel_history: [],
      }],
    } as unknown as Plan
    const road = [office, [55.705, 37.706], first]
    const geometry = {
      available: true,
      source: 'osrm',
      profile: 'driving',
      routes: { E1: road },
      legs: { E1: [road] },
      errors: [],
    }

    const paths = pathsFromPlan(stale, scenario, orders, geometry)

    expect(paths.legs.E1[0]).toEqual(road)
    expect(paths.estimated.E1).toEqual([false])
  })

  it('рисует прямую и помечает её оценкой, когда дороги нет', () => {
    const bare = {
      id: 'p2',
      routes: [{ engineer_id: 'E1', stops: [{ order_id: 'A' }], travel_history: [] }],
    } as unknown as Plan

    const paths = pathsFromPlan(bare, scenario, orders)

    expect(paths.legs.E1[0]).toEqual([office, first])
    expect(paths.estimated.E1).toEqual([true])
    expect(paths.detours.E1).toBeUndefined()
  })
})
