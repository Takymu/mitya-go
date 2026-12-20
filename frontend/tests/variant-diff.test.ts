import { describe, expect, it } from 'vitest'

import { quietestPlan } from '../src/useEventReview'
import { changesBetween, planChanges, verdictAgainst } from '../src/variant-diff'
import type { Metrics, Plan } from '../src/types'

const metrics = (over: Partial<Metrics>): Metrics =>
  ({ assigned: 10, engineers_used: 4, distance_total_km: 100, late_risk: 0, rescheduled: 0, ...over }) as Metrics

const plan = (routes: Record<string, string[]>): Plan =>
  ({
    id: 'p',
    metrics: { distance_by_engineer: {} },
    routes: Object.entries(routes).map(([engineer_id, ids]) => ({
      engineer_id,
      stops: ids.map((order_id) => ({ order_id })),
    })),
  }) as unknown as Plan

describe('verdictAgainst', () => {
  it('writes coverage, engineers and km phrases', () => {
    const verdict = verdictAgainst(metrics({ assigned: 12, engineers_used: 5, distance_total_km: 118 }), metrics({}))
    expect(verdict.pros).toEqual(['на 2 заявки больше'])
    expect(verdict.cons).toEqual(['занят ещё один инженер', 'на 18 км длиннее'])
  })

  it('does not praise fewer km or engineers when coverage drops', () => {
    const verdict = verdictAgainst(metrics({ assigned: 8, engineers_used: 3, distance_total_km: 60 }), metrics({}))
    expect(verdict.pros).toEqual([])
    expect(verdict.cons).toEqual(['на 2 заявки меньше'])
  })

  it('praises shorter km when coverage is kept', () => {
    expect(verdictAgainst(metrics({ distance_total_km: 80 }), metrics({})).pros).toEqual(['на 20 км короче'])
  })
})

describe('changesBetween', () => {
  it('finds visits and routes that differ between plans', () => {
    const reference = plan({ E1: ['A', 'B'], E2: ['C'] })
    const other = plan({ E1: ['A', 'C', 'D'], E2: [] })
    const changes = changesBetween(reference, other)
    expect(changes.added.map((ref) => ref.stop.order_id)).toEqual(['D'])
    expect(changes.removed.map((ref) => ref.stop.order_id)).toEqual(['B'])
    expect(changes.changed.map((c) => [c.orderId, c.kinds])).toEqual([['C', ['engineer']]])
    expect(changes.routes.map((route) => route.engineerId)).toEqual(['E1', 'E2'])
  })
})

const timed = (routes: Record<string, [string, string][]>): Plan =>
  ({
    id: 'p',
    metrics: { distance_by_engineer: {} },
    routes: Object.entries(routes).map(([engineer_id, stops]) => ({
      engineer_id,
      stops: stops.map(([order_id, start]) => ({ order_id, start, finish: start })),
    })),
  }) as unknown as Plan

describe('planChanges', () => {
  it('counts a 15 minute shift and puts a 14 minute shift into the order line', () => {
    const before = timed({ E1: [['A', '10:00'], ['B', '12:00']] })
    const after = timed({ E1: [['A', '10:14'], ['B', '12:15']] })
    const changes = planChanges(before, after)
    expect(changes.count).toBe(1)
    expect(changes.shifted).toEqual([{ orderId: 'B', minutes: 15 }])
    expect(changes.order).toEqual(['A'])
  })

  it('puts a sequence change without a real shift into the order line only', () => {
    const before = timed({ E1: [['A', '10:00'], ['B', '10:05']] })
    const after = timed({ E1: [['B', '10:00'], ['A', '10:05']] })
    const changes = planChanges(before, after)
    expect(changes.count).toBe(0)
    expect(changes.order).toEqual(['A', 'B'])
  })

  it('does not mark later stops as reordered when a stop is inserted before them', () => {
    const before = timed({ E1: [['A', '10:00'], ['B', '11:00'], ['C', '12:00']] })
    const after = timed({ E1: [['A', '10:00'], ['SOS', '10:30'], ['B', '11:00'], ['C', '12:00']] })
    const changes = planChanges(before, after)
    expect(changes.order).toEqual([])
    expect(changes.added).toEqual(['SOS'])
  })

  it('names the receiving engineer of a transfer and counts removals', () => {
    const before = timed({ E1: [['A', '10:00'], ['C', '11:00']], E9: [] })
    const after = timed({ E1: [], E9: [['A', '10:00'], ['N', '12:00']] })
    const changes = planChanges(before, after)
    expect(changes.transferred).toEqual([{ orderId: 'A', from: 'E1', to: 'E9' }])
    expect(changes.removed).toEqual(['C'])
    expect(changes.added).toEqual(['N'])
    expect(changes.count).toBe(2)
  })
})

describe('quietestPlan', () => {
  const before = timed({ E1: [['A', '10:00'], ['B', '11:00']], E2: [] })
  const record = (assigned: number, after: Plan) => ({ before, after: { ...after, metrics: { ...after.metrics, assigned, urgent_assigned: 1 } } })
  const calm = timed({ E1: [['A', '10:00'], ['B', '11:00'], ['SOS', '12:00']], E2: [] })
  const busy = timed({ E1: [['SOS', '10:00']], E2: [['A', '10:00'], ['B', '11:00']] })

  it('preselects the variant with fewer changes at equal coverage', () => {
    const records = { busy: record(3, busy), calm: record(3, calm) } as unknown as Parameters<typeof quietestPlan>[0]
    expect(quietestPlan(records, 'busy')).toBe('calm')
  })

  it('keeps the recommended variant when the quieter one covers less', () => {
    const records = { busy: record(3, busy), calm: record(2, calm) } as unknown as Parameters<typeof quietestPlan>[0]
    expect(quietestPlan(records, 'busy')).toBe('busy')
  })
})
