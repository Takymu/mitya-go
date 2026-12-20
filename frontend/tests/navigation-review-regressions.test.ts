import { expect, it } from 'vitest'
import { fixture } from '../src/data/fixture-transport'
import type { LatLon } from '../src/geo'
import type { PathsView } from '../src/kernel/types'
import { dayRows } from '../src/plugins/engineer-app/engineer-day'
import { navigationLeg } from '../src/plugins/engineer-app/navigation'

it('preserves the last driving bend when the customer door extends the street path', () => {
  const view = fixture('kernel.plan')
  const engineer = view.engineers.find((item) => view.routes[item.id]?.visits.length)!
  const rows = dayRows(view.routes[engineer.id], view.orders, undefined, {})
  const door = rows[0].order!.point!
  const line: LatLon[] = [[door.lat - 0.004, door.lon - 0.004], [door.lat - 0.002, door.lon - 0.004], [door.lat - 0.002, door.lon], [door.lat - 0.0001, door.lon]]
  const paths: PathsView = { plan: view.plan, legs: { [engineer.id]: [line] }, estimated: { [engineer.id]: [false] }, detours: {} }
  const parking = { engineer_id: engineer.id, order_id: rows[0].visit.order_id, spot: door, kind: 'street', search_minutes: 2, walk_minutes: 1, walk_m: 100, arrive_at_s: 0 }
  const leg = navigationLeg(rows, 0, { ...engineer, mode: 'car' }, paths, parking)!

  expect(leg.segments[0].path.slice(0, -1)).toEqual(line.slice(0, 3))
  expect(leg.segments[0].path.at(-1)).toEqual(leg.segments[1].path[0])
  expect(leg.segments[1].path.at(-1)).toEqual([door.lat, door.lon])
})

