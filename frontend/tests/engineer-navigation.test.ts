import { describe, expect, it } from 'vitest'
import { fixture } from '../src/data/fixture-transport'
import type { PathsView } from '../src/kernel/types'
import { currentIndex, dayRows } from '../src/plugins/engineer-app/engineer-day'
import { navigationLeg, navigationStages, navigatorUrl } from '../src/plugins/engineer-app/navigation'

const view = fixture('kernel.plan')
const engineer = view.engineers.find((item) => (view.routes[item.id]?.visits.length ?? 0) > 1)!
const rows = dayRows(view.routes[engineer.id], view.orders, undefined, {})
const plan = { id: 'selected', version: 3 }
const first = rows[0].order!.point!
const second = rows[1].order!.point!
const firstPath: [number, number][] = [[engineer.start!.lat, engineer.start!.lon], [first.lat, first.lon]]
const secondPath: [number, number][] = [[first.lat, first.lon], [first.lat + 0.001, first.lon], [second.lat, second.lon]]
const paths: PathsView = { plan, legs: { [engineer.id]: [firstPath, secondPath] }, estimated: { [engineer.id]: [true, false] }, detours: {} }

describe('engineer navigation selection', () => {
  it('starts at the engineer start, then selects only the next unfinished stop and its exact leg', () => {
    expect(navigationLeg(rows, 0, engineer, paths, null, undefined, plan)!.origin).toEqual(engineer.start)
    const done = rows.map((row, index) => ({ ...row, finished: index === 0 }))
    const leg = navigationLeg(done, currentIndex(done), engineer, paths, null, undefined, plan)!
    expect(leg.origin).toEqual(first)
    expect(leg.destination).toEqual(second)
    expect(leg.segments[0].path).toBe(secondPath)
    expect(leg.row.visit.arrive).toBe(rows[1].visit.arrive)
    expect(leg.row.visit.travel_m).toBe(rows[1].visit.travel_m)
    expect(navigationLeg(done, -1, engineer, paths, null)).toBeNull()
  })

  it('rejects a different selected plan or plan version without changing the path arrays', () => {
    expect(navigationLeg(rows, 1, engineer, paths, null, undefined, { ...plan, id: 'other' })!.segments).toEqual([])
    expect(navigationLeg(rows, 1, engineer, paths, null, undefined, { ...plan, version: 4 })!.segments).toEqual([])
    expect(paths.legs[engineer.id][1]).toEqual(secondPath)
  })

  it.each(['car', 'foot', 'bike'])('uses the supplied %s shape and marks an estimated shape', (mode) => {
    const leg = navigationLeg(rows, 0, { ...engineer, mode }, paths, null)!
    expect(leg.segments).toEqual([{ mode, path: firstPath, estimated: true }])
    expect(navigationStages(leg)[0].distanceM).toBeGreaterThanOrEqual(0)
  })

  it('keeps actual transit line, stop and timing instructions in walk, ride, walk order', () => {
    const text = { key: 'travel-transit.ride', params: { mode: 'bus', line: '727', board: 'A', alight: 'B', minutes: 4, wait: 8 } }
    const transit = { trips: [[{ mode: 'walk', path: firstPath }, { mode: 'bus', line: '727', path: secondPath, text }, { mode: 'walk', path: firstPath }]] }
    const leg = navigationLeg(rows, 0, { ...engineer, mode: 'public' }, paths, null, transit)!
    const stages = navigationStages(leg)
    expect(stages.map((stage) => stage.mode)).toEqual(['foot', 'public', 'foot'])
    expect(stages[1].text).toEqual(text)
    expect(leg.segments[1].path).toBe(secondPath)
    expect(stages[1].distanceM).toBeGreaterThan(0)
  })

  it('places parking between the road and the final walk and preserves the source geometry', () => {
    const parking = { engineer_id: engineer.id, order_id: rows[1].visit.order_id, spot: { lat: second.lat, lon: second.lon }, kind: 'street', search_minutes: 4, walk_minutes: 3, walk_m: 100, arrive_at_s: 0 }
    const before = secondPath.map((point) => [...point])
    const leg = navigationLeg(rows, 1, { ...engineer, mode: 'car' }, paths, parking)!
    expect(navigationStages(leg).map((stage) => stage.mode)).toEqual(['car', 'parking', 'foot'])
    expect(navigationStages(leg).map((stage) => stage.duration)).toEqual([null, 4, 3])
    expect(navigationStages(leg)[2].distanceM).toBe(100)
    expect(leg.segments[0].path.at(-1)).toEqual(leg.parkingPoint)
    expect(leg.segments[1].path[0]).toEqual(leg.parkingPoint)
    expect(leg.segments[1].path.at(-1)).toEqual([second.lat, second.lon])
    expect(secondPath).toEqual(before)
  })

  it('marks an offstreet connection estimated and ends the car leg at the supplied parking spot', () => {
    const parking = { engineer_id: engineer.id, order_id: rows[1].visit.order_id, spot: { lat: first.lat + 0.001, lon: first.lon }, kind: 'lot', search_minutes: 2, walk_minutes: 5, walk_m: 350, arrive_at_s: 0 }
    const leg = navigationLeg(rows, 1, { ...engineer, mode: 'car' }, paths, parking)!
    expect(leg.segments[0].path.at(-1)).toEqual([parking.spot.lat, parking.spot.lon])
    expect(leg.segments[0].estimated).toBe(true)
    expect(leg.segments[1].estimated).toBe(true)
  })

  it('retains both planned endpoints and mode in the secondary Yandex action', () => {
    const url = new URL(navigatorUrl(second, 'bike', first))
    expect(url.searchParams.get('rtext')).toBe(`${first.lat},${first.lon}~${second.lat},${second.lon}`)
    expect(url.searchParams.get('rtt')).toBe('bc')
  })
})
