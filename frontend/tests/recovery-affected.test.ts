import { describe, expect, it } from 'vitest'

import {
  affectedOrders,
  nextDate,
  postponedOrders,
  requestRecoveryTab,
  takeRecoveryRequest,
  RECOVERY_TAB,
} from '../src/plugins/recommendations/affected'
import type { CompareView, Event, Visit, VisitChange } from '../src/kernel/types'

function visit(orderId: string, start: number): Visit {
  return {
    order_id: orderId,
    depart: start - 10,
    arrive: start - 5,
    start,
    finish: start + 30,
    travel_min: 10,
    travel_m: 1000,
    frozen: false,
  }
}

function change(orderId: string, kind: VisitChange['kind'], from: number | null, to: number | null): VisitChange {
  return {
    order_id: orderId,
    kind,
    source: from === null ? null : 'E01',
    target: to === null ? null : 'E02',
    before: from === null ? null : visit(orderId, from),
    after: to === null ? null : visit(orderId, to),
  }
}

function compare(...visits: VisitChange[]): CompareView {
  return { visits } as unknown as CompareView
}

describe('affected orders', () => {
  it('separates new losses from orders unassigned before the event', () => {
    const view = compare(
      change('V-001', 'dropped', 600, null),
      change('V-002', 'moved', 660, 660),
      change('V-003', 'shifted', 720, 750),
      change('V-004', 'shifted', 780, 790),
      change('V-005', 'reordered', 840, 840),
      change('V-006', 'dropped', 900, null),
      change('V-007', 'placed', null, 960),
    )

    expect(affectedOrders(view, ['V-006'])).toEqual([
      { orderId: 'V-001', kind: 'dropped' },
      { orderId: 'V-002', kind: 'moved' },
      { orderId: 'V-003', kind: 'shifted' },
    ])
  })

  it('keeps a shift of the threshold and drops a shorter one', () => {
    const view = compare(change('V-001', 'shifted', 600, 615), change('V-002', 'shifted', 600, 614))

    expect(affectedOrders(view, [], 15)).toEqual([{ orderId: 'V-001', kind: 'shifted' }])
  })

  it('reads nothing without a comparison', () => {
    expect(affectedOrders(null, [])).toEqual([])
  })
})

describe('postponed queue', () => {
  const events: Event[] = [
    { id: 'recommendations.postpone.V-001', at: 800, kind: 'order-postponed', data: { order_id: 'V-001', until: 1440 } },
    { id: 'other.postpone.V-002', at: 810, kind: 'order-postponed', data: { order_id: 'V-002', until: 1440 } },
    { id: 'recommendations.postpone.V-003', at: 820, kind: 'order-postponed', data: { order_id: 'V-003', until: 1440 } },
    { id: 'recommendations.postpone.V-001', at: 830, kind: 'order-postponed', data: { order_id: 'V-001', until: 1440 } },
  ]

  it('reads order-postponed events with the next date', () => {
    expect(postponedOrders(events, '2026-08-17')).toEqual([
      { orderId: 'V-001', date: '2026-08-18' },
      { orderId: 'V-003', date: '2026-08-18' },
    ])
  })

  it('moves across a month end', () => {
    expect(nextDate('2026-08-31')).toBe('2026-09-01')
  })
})

describe('recovery tab request', () => {
  it('takes a request once', () => {
    requestRecoveryTab()

    expect(takeRecoveryRequest()).toBe(true)
    expect(takeRecoveryRequest()).toBe(false)
    expect(RECOVERY_TAB).toBe('recommendations.recovery')
  })
})
