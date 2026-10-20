import { describe, expect, it } from 'vitest'

import { trayLevel, unservedEmergencies } from '../src/analysis/tray'
import type { SimEvent } from '../src/sim'
import type { Metrics } from '../src/types'

const CALM: Metrics = {
  orders_total: 66,
  assigned: 66,
  unassigned: 0,
  urgent_total: 2,
  urgent_assigned: 2,
  engineers_total: 12,
  engineers_used: 10,
  distance_total_km: 172.4,
  distance_per_order_km: 2.6,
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

describe('trayLevel', () => {
  it('stays calm when every order is placed and nothing is at risk', () => {
    expect(trayLevel(CALM, [])).toBe('calm')
  })

  it('asks for attention when an order is not placed', () => {
    expect(trayLevel({ ...CALM, assigned: 65, unassigned: 1 }, [])).toBe('attention')
  })

  it('asks for attention when a visit starts after its promised window', () => {
    expect(trayLevel({ ...CALM, rescheduled: 1 }, [])).toBe('attention')
  })

  it('stays calm when visits only start close to the window end', () => {
    expect(trayLevel({ ...CALM, late_risk: 4 }, [])).toBe('calm')
  })

  it('reports a problem when an emergency is not placed, whatever else holds', () => {
    expect(trayLevel({ ...CALM, assigned: 65, unassigned: 1, urgent_assigned: 1, late_risk: 2 }, [])).toBe('problem')
  })

  it('reports a problem while an emergency waits for the dispatcher decision', () => {
    expect(trayLevel(CALM, [emergency('running')])).toBe('problem')
  })

  it('reports a problem after the dispatcher kept the old plan for an emergency', () => {
    expect(trayLevel(CALM, [emergency('rejected')])).toBe('problem')
  })

  it('stays calm when an emergency was applied to the plan', () => {
    expect(trayLevel(CALM, [emergency('done')])).toBe('calm')
  })
})

describe('unservedEmergencies', () => {
  it('counts emergencies missing from the plan and those declined or awaiting a decision', () => {
    const events = [emergency('rejected'), emergency('running'), emergency('done'), emergency('pending'), cancel('rejected')]

    expect(unservedEmergencies({ ...CALM, urgent_assigned: 1 }, events)).toBe(3)
  })
})

function emergency(status: SimEvent['status']): SimEvent {
  return { id: `SOS-${status}`, source: 'added', status, event: { type: 'urgent_order', time: '14:07', order: { id: `SOS-${status}` } } }
}

function cancel(status: SimEvent['status']): SimEvent {
  return { id: `cancel-${status}`, source: 'scenario', status, event: { type: 'cancel_order', time: '12:00', order_id: 'A-1' } }
}
