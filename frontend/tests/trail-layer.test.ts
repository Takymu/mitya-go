import { describe, expect, it } from 'vitest'

import type { LatLon } from '../src/geo'
import type { PathsView } from '../src/kernel/types'
import { trailLayerMarkers, TRAIL_MARKER_BUDGET } from '../src/map/trailLayer'

const project = (point: LatLon): [number, number] => [point[1] * 1000, point[0] * 1000]
const everywhere = () => true

function line(fromLon: number, toLon: number): LatLon[] {
  return [[0, fromLon], [0, toLon]]
}

function paths(overrides: Partial<PathsView> = {}): PathsView {
  return { plan: { id: 'p1', version: 1 }, legs: {}, detours: {}, estimated: {}, ...overrides }
}

describe('значки слоя следов', () => {
  it('держит общий предел на все маршруты и отрезки', () => {
    const legs = Object.fromEntries(
      Array.from({ length: 8 }, (_, engineer) => [
        `E${engineer}`,
        Array.from({ length: 5 }, () => line(0, 0.5)),
      ]),
    )
    const indexes = Object.fromEntries(Object.keys(legs).map((id) => [id, [false, false, false, false, false]]))

    const markers = trailLayerMarkers({
      paths: paths({ legs, estimated: indexes }),
      transportOf: () => 'foot',
      opacityOf: () => 1,
      project,
      inViewport: everywhere,
      zoom: 12,
      budget: 100,
    })

    expect(markers.length).toBe(100)
    expect(markers.length).toBeLessThanOrEqual(TRAIL_MARKER_BUDGET)
  })

  it('оставляет только значки внутри видимой области', () => {
    const markers = trailLayerMarkers({
      paths: paths({ legs: { E1: [line(0, 0.1)] }, estimated: { E1: [false] } }),
      transportOf: () => 'foot',
      opacityOf: () => 1,
      project,
      inViewport: (point) => point[1] < 0.05,
      zoom: 12,
    })

    expect(markers.length).toBeGreaterThan(0)
    expect(markers.every((marker) => marker.point[1] < 0.05)).toBe(true)
  })

  it('не ставит значки на оценочный отрезок', () => {
    const markers = trailLayerMarkers({
      paths: paths({ legs: { E1: [line(0, 0.1)] }, estimated: { E1: [true] } }),
      transportOf: () => 'foot',
      opacityOf: () => 1,
      project,
      inViewport: everywhere,
      zoom: 12,
    })

    expect(markers).toEqual([])
  })

  it('ставит значки транспорта на пройденный объезд', () => {
    const road = trailLayerMarkers({
      paths: paths({
        detours: {
          E1: [{ at_s: 540, point: { lat: 0, lon: 0.1, address: '' }, line: line(0, 0.1), estimated: false }],
        },
      }),
      transportOf: () => 'bike',
      opacityOf: () => 1,
      project,
      inViewport: everywhere,
      zoom: 12,
    })
    const estimated = trailLayerMarkers({
      paths: paths({
        detours: {
          E1: [{ at_s: 540, point: { lat: 0, lon: 0.1, address: '' }, line: line(0, 0.1), estimated: true }],
        },
      }),
      transportOf: () => 'bike',
      opacityOf: () => 1,
      project,
      inViewport: everywhere,
      zoom: 12,
    })

    expect(road.length).toBeGreaterThan(0)
    expect(road.every((marker) => marker.kind === 'bike')).toBe(true)
    expect(estimated).toEqual([])
  })

  it('показывает пешие и транспортные значки только на своих участках поездки', () => {
    const markers = trailLayerMarkers({
      paths: paths({ legs: { E1: [line(0, 0.8)] } }),
      segments: { E1: [
        { mode: 'foot', path: line(0, 0.4), estimated: false },
        { mode: 'public', path: line(0.4, 0.8), estimated: false },
      ] },
      transportOf: () => 'public',
      opacityOf: () => 1,
      project,
      inViewport: everywhere,
      zoom: 12,
    })

    expect(markers.some((marker) => marker.kind === 'footprint' && marker.point[1] < 0.4)).toBe(true)
    expect(markers.some((marker) => marker.kind === 'bus' && marker.point[1] > 0.4)).toBe(true)
    expect(markers.some((marker) => marker.kind === 'bus' && marker.point[1] < 0.4)).toBe(false)
  })
})
