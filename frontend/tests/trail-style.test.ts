import { describe, expect, it } from 'vitest'

import type { LatLon } from '../src/geo'
import { trailMarkers, trailStyle } from '../src/map/trailStyle'
import type { Transport } from '../src/types'

const project = (point: LatLon): [number, number] => [point[1] * 1000, point[0] * 1000]
const east: LatLon[] = [[0, 0], [0, 0.1]]
const north: LatLon[] = [[0, 0], [0.1, 0]]

const transportStyles = (transport: Transport) => trailStyle({ transport, travelled: false, estimated: false })

describe('стиль следа', () => {
  it('даёт каждому транспорту свой штрих, толщину и значок', () => {
    const foot = transportStyles('foot')
    const bike = transportStyles('bike')
    const car = transportStyles('car')
    const bus = transportStyles('public')

    expect([foot.marker, bike.marker, car.marker, bus.marker]).toEqual(['footprint', 'bike', 'car', 'bus'])
    expect(foot.dashArray).toBe('1 6')
    expect(bike.dashArray).toBe('7 4')
    expect(car.dashArray).toBeUndefined()
    expect(bus.dashArray).toBe('12 4 2 4')
    expect(new Set([foot.weight, bike.weight, car.weight, bus.weight]).size).toBeGreaterThan(1)
  })

  it('делает пройденный отрезок плотнее планового', () => {
    const planned = trailStyle({ transport: 'bike', travelled: false, estimated: false })
    const travelled = trailStyle({ transport: 'bike', travelled: true, estimated: false })

    expect(travelled.weight).toBeGreaterThan(planned.weight)
    expect(travelled.dashArray).toBe(planned.dashArray)
    expect(travelled.opacity).toBeGreaterThan(planned.opacity)
  })

  it('рисует оценочный отрезок пунктиром без значка', () => {
    const estimated = trailStyle({ transport: 'car', travelled: false, estimated: true })

    expect(estimated.dashArray).toBe('3 5')
    expect(estimated.marker).toBe('none')
    expect(estimated.weight).toBeLessThan(transportStyles('car').weight)
  })
})

describe('значки вдоль линии', () => {
  it('ставит следы через равные пиксели и смотрит по направлению линии', () => {
    const markers = trailMarkers(east, project, 25, 100)

    expect(markers).toHaveLength(4)
    expect(markers.map((marker) => marker.point[1])).toEqual([0.0125, 0.0375, 0.0625, 0.0875].map((value) => expect.closeTo(value)))
    expect(markers.every((marker) => marker.bearing === 0)).toBe(true)
  })

  it('считает угол по экрану, а точку возвращает в широте и долготе', () => {
    const markers = trailMarkers(north, project, 40, 100)

    expect(markers).toHaveLength(2)
    expect(markers[0].point[0]).toBeCloseTo(0.025)
    expect(markers[0].point[1]).toBe(0)
    expect(markers[0].bearing).toBe(90)
  })

  it('ограничивает число значков на длинной линии', () => {
    const markers = trailMarkers(east, (point) => [point[1] * 10000, 0], 10, 5)

    expect(markers.length).toBeLessThanOrEqual(5)
  })

  it('не ставит значки на слишком короткую линию', () => {
    expect(trailMarkers([[0, 0], [0, 0.0001]], project, 22, 10)).toEqual([])
    expect(trailMarkers([[0, 0]], project, 22, 10)).toEqual([])
  })

  it('кэширует отсчёт по геометрии и масштабу', () => {
    const path = [[0, 0], [0, 0.1]] as LatLon[]
    let calls = 0
    const counting = (point: LatLon): [number, number] => {
      calls += 1
      return project(point)
    }

    const first = trailMarkers(path, counting, 25, 100, 12)
    const again = trailMarkers(path, counting, 25, 100, 12)
    expect(again).toBe(first)
    expect(calls).toBe(2)

    trailMarkers(path, counting, 25, 100, 13)
    expect(calls).toBe(4)
  })
})
