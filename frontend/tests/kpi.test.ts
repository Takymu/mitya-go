import { describe, expect, it } from 'vitest'

import { createElement } from 'react'
import { renderToString } from 'react-dom/server'

import { KpiStrip } from '../src/components/KpiStrip'
import type { KpiView } from '../src/derive'
import { difference, emergenciesInNorm, signedNumber, engineerPool, idleVisits, loadRange, ordersPerEngineer, startedWithMargin, travelShare } from '../src/kpi'
import type { Metrics, Plan } from '../src/types'

const metrics = (fields: Partial<Metrics>) => ({
  assigned: 62,
  late_risk: 2,
  engineers_used: 10,
  travel_min_total: 600,
  work_min_total: 2400,
  wait_min_total: 300,
  utilization_by_engineer: {},
  response_measured: 0,
  response_over_norm: 0,
  ...fields,
}) as Metrics

describe('emergencies in the two hour norm', () => {
  it('counts measured emergencies that were not over the norm', () => {
    expect(emergenciesInNorm(metrics({ response_measured: 4, response_over_norm: 1 }))).toEqual({ part: 3, whole: 4 })
  })

  it('has no ratio when no emergency was measured', () => {
    expect(emergenciesInNorm(metrics({ response_measured: 0 }))).toBeNull()
  })
})

describe('work started with margin before the window ends', () => {
  it('counts placed visits without the late risk', () => {
    expect(startedWithMargin(metrics({ assigned: 62, late_risk: 2 }))).toEqual({ part: 60, whole: 62 })
  })

  it('has no ratio for a plan without placed orders', () => {
    expect(startedWithMargin(metrics({ assigned: 0, late_risk: 0 }))).toBeNull()
  })
})

describe('share of time on the road', () => {
  it('divides travel by travel and work', () => {
    expect(travelShare(metrics({ travel_min_total: 600, work_min_total: 2400 }))).toBeCloseTo(0.2)
  })

  it('has no share without travel and work', () => {
    expect(travelShare(metrics({ travel_min_total: 0, work_min_total: 0 }))).toBeNull()
  })
})

describe('orders per engineer', () => {
  it('divides placed orders by engineers who go out', () => {
    expect(ordersPerEngineer(metrics({ assigned: 62, engineers_used: 10 }))).toBeCloseTo(6.2)
  })

  it('has no value when nobody goes out', () => {
    expect(ordersPerEngineer(metrics({ assigned: 0, engineers_used: 0 }))).toBeNull()
  })
})

describe('engineer load range', () => {
  it('gives the least, the mean and the most load of engineers who worked', () => {
    expect(loadRange(metrics({ utilization_by_engineer: { e1: 0.9, e2: 0.44, e3: 0.52 } }))).toEqual({ least: 0.44, mean: 0.62, most: 0.9 })
  })

  it('has no range when nobody worked', () => {
    expect(loadRange(metrics({ utilization_by_engineer: {} }))).toBeNull()
  })
})

const withWaits = (...routes: number[][]) =>
  ({ routes: routes.map((waits) => ({ stops: waits.map((wait_min) => ({ wait_min })) })) }) as unknown as Plan

describe('idle visits', () => {
  it('counts visits that wait an hour or longer, the longest and the sum', () => {
    expect(idleVisits(withWaits([0, 59], [60, 406]))).toEqual({ count: 2, longest: 406, total: 466 })
  })

  it('finds no idle in a plan with short waits only', () => {
    expect(idleVisits(withWaits([0, 59], []))).toEqual({ count: 0, longest: 0, total: 0 })
  })
})

describe('engineers from the pool', () => {
  it('splits engineers who go out into own and taken from the pool', () => {
    expect(engineerPool(metrics({ engineers_used: 11, pool_used: 3 } as Partial<Metrics>))).toEqual({ own: 8, pool: 3 })
  })

  it('has no split when the server gives no pool fields', () => {
    expect(engineerPool(metrics({ engineers_used: 11 }))).toBeNull()
  })
})

describe('signed differences', () => {
  it('marks zero after rounding and keeps the sign otherwise', () => {
    expect(signedNumber(0.04, 1)).toBe('±0')
    expect(signedNumber(26, 0)).toBe('+26')
    expect(signedNumber(-86.14, 1)).toBe('-86,1')
    expect(signedNumber(-0.031, 0, true)).toBe('-3\u00a0%')
    expect(signedNumber(0.004, 0, true)).toBe('±0')
  })
})

describe('difference against the baseline', () => {
  it('gives no colour to a difference that rounds away', () => {
    expect(difference(0.2004, 0.2, 0, false, true)).toEqual({ delta: '±0', better: null })
    expect(difference(6.24, 6.2, 1, true)).toEqual({ delta: '±0', better: null })
  })

  it('compares the shown rounded values, not the raw ones', () => {
    expect(difference(0.204, 0.196, 0, false, true)).toEqual({ delta: '±0', better: null })
    expect(difference(6.66, 6.74, 1, true)).toEqual({ delta: '±0', better: null })
    expect(difference(177.96, 177.94, 1, false)).toEqual({ delta: '+0,1', better: false })
  })

  it('colours by direction when the shown difference is not zero', () => {
    expect(difference(6.6, 3.3, 1, true)).toEqual({ delta: '+3,3', better: true })
    expect(difference(0.26, 0.4, 0, false, true)).toEqual({ delta: '-14\u00a0%', better: true })
  })

  it('shows a lower share started with margin as worse even with more placed orders', () => {
    expect(difference(57 / 62, 50 / 50, 0, true, true)).toEqual({ delta: '-8\u00a0%', better: false })
  })
})

const view = (response: KpiView['response']): KpiView => ({
  assigned: 66,
  total: 66,
  engineersUsed: 10,
  engineersTotal: 12,
  km: 172,
  rescheduled: 0,
  tiers: [{ tier: 1, assigned: 3, total: 3 }],
  response,
})

const strip = (kpi: KpiView, live = false) => renderToString(createElement(KpiStrip, { view: kpi, live, before: null, baseline: null }))

describe('emergency card in the kpi strip', () => {
  it('shows emergencies in the norm and the response when they were measured', () => {
    const html = strip(view({ median: 15, max: 15, over: 0, measured: 1 }))
    expect(html).toContain('with-emergencies')
    expect(html).toContain('kpi-emergencies')
    expect(html).toContain('реакция 15 мин, максимум 15 мин')
  })

  it('has no card on a day without measured emergencies', () => {
    expect(strip(view(null))).not.toContain('kpi-emergencies')
  })

  it('names the tiers in the legend', () => {
    expect(strip(view(null))).toMatch(/tier-dot t1"><\/i>аварии</)
  })

  it('keeps the card of the settled plan when the strip mounts again during a run', () => {
    strip(view({ median: 15, max: 15, over: 0, measured: 1 }))
    expect(strip(view(null), true)).toContain('kpi-emergencies')
  })

  it('shows no card during a run after a plan without measured emergencies', () => {
    strip(view(null))
    expect(strip(view(null), true)).not.toContain('kpi-emergencies')
  })
})
