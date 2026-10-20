import { describe, expect, it } from 'vitest'

import { comparePair } from '../src/derive'
import type { Metrics } from '../src/types'

const PLAN: Metrics = {
  orders_total: 66,
  assigned: 64,
  unassigned: 2,
  urgent_total: 3,
  urgent_assigned: 3,
  engineers_total: 12,
  engineers_used: 10,
  distance_total_km: 172.4,
  distance_per_order_km: 2.7,
  distance_by_engineer: {},
  travel_min_total: 300,
  work_min_total: 2000,
  wait_min_total: 40,
  utilization_by_engineer: {},
  extra_engineers_needed: 0,
  late_risk: 0,
  rescheduled: 0,
  response_measured: 0,
  response_median_min: 0,
  response_max_min: 0,
  response_over_norm: 0,
}

describe('comparePair', () => {
  it('lists coverage rows above engineers and km', () => {
    expect(comparePair(PLAN, PLAN).rows.map((row) => row.key)).toEqual(['emergencies', 'orders', 'engineers', 'km'])
  })

  it('compares plan A against plan B with deltas from A', () => {
    const other = { ...PLAN, assigned: 62, engineers_used: 11, distance_total_km: 150.4 }

    const rows = comparePair(PLAN, other).rows

    expect(rows[1]).toEqual({ key: 'orders', a: 64, b: 62, delta: 2, better: true })
    expect(rows[2]).toEqual({ key: 'engineers', a: 10, b: 11, delta: -1, better: true })
  })

  it('does not judge km when the plans cover a different number of orders', () => {
    const other = { ...PLAN, assigned: 62, distance_total_km: 150.4 }

    expect(comparePair(PLAN, other).rows[3]).toMatchObject({ key: 'km', delta: 22, better: null })
  })

  it('lets one emergency outweigh more orders and fewer km', () => {
    const fewerEmergencies = { ...PLAN, urgent_assigned: 2, assigned: 66, distance_total_km: 120 }

    expect(comparePair(PLAN, fewerEmergencies)).toMatchObject({ winner: 'a', decidedBy: 'emergencies' })
    expect(comparePair(fewerEmergencies, PLAN)).toMatchObject({ winner: 'b', decidedBy: 'emergencies' })
  })

  it('decides by km only when coverage and engineers are equal', () => {
    const shorter = { ...PLAN, distance_total_km: 160.1 }

    expect(comparePair(PLAN, shorter)).toMatchObject({ winner: 'b', decidedBy: 'km' })
  })

  it('finds no winner for plans with the same numbers', () => {
    expect(comparePair(PLAN, { ...PLAN, distance_total_km: 172.41 })).toMatchObject({ winner: null, decidedBy: null })
  })
})
