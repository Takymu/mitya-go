import { describe, expect, it } from 'vitest'

import { pointAlong } from '../src/geo'

const TRIP_POSITION = {
  path: [
    [0, 0],
    [0, 1],
    [3, 1],
  ],
  points: [
    { fraction: 0, position: [0, 0] },
    { fraction: 0.125, position: [0, 0.5] },
    { fraction: 0.25, position: [0, 1] },
    { fraction: 0.5, position: [1, 1] },
    { fraction: 0.75, position: [2, 1] },
    { fraction: 1, position: [3, 1] },
  ],
}

describe('position on a trip', () => {
  it('interpolates by segment length with the inline fixture, since backend/tests/acceptance/data/trip-position.json is absent', () => {
    for (const point of TRIP_POSITION.points) {
      const found = pointAlong(TRIP_POSITION.path, point.fraction)
      expect(found?.[0]).toBeCloseTo(point.position[0], 6)
      expect(found?.[1]).toBeCloseTo(point.position[1], 6)
    }
  })
})
