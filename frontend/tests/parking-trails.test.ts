import { describe, expect, it } from 'vitest'

import { parkingLayerVisits } from '../src/map/trailLayer'
import { parkingWalk } from '../src/map/trailPaths'
import type { ParkingVisit } from '../src/map/useParking'
import type { Order } from '../src/types'

const parkingVisit: ParkingVisit = {
  engineer_id: 'E1', order_id: 'A', kind: 'street',
  spot: { lat: 55.75, lon: 37.62 }, search_minutes: 3, walk_minutes: 2, arrive_at_s: 36000,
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
    expect(parkingWalk(parkingVisit, null)).toEqual([])
    expect(parkingWalk({ ...parkingVisit, spot: { lat: 55.752, lon: 37.622 } }, [55.75, 37.62])).toEqual([[55.752, 37.622], [55.75, 37.62]])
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
