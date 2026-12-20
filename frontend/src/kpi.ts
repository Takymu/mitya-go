import { currentLang } from './i18n/i18n'
import type { Metrics, Plan } from './types'

export const IDLE_MIN = 60

const NO_DIFFERENCE = '±0'

export interface Ratio {
  part: number
  whole: number
}

export function emergenciesInNorm(m: Metrics): Ratio | null {
  return emergencyRatio(m.response_measured, m.response_over_norm)
}

export function emergencyRatio(measured: number, overNorm: number): Ratio | null {
  return ratio(measured - overNorm, measured)
}

export function startedWithMargin(m: Metrics): Ratio | null {
  return m.late_risk === null ? null : ratio(m.assigned - m.late_risk, m.assigned)
}

export interface LoadRange {
  least: number
  mean: number
  most: number
}

export function travelShare(m: Metrics): number | null {
  return share(m.travel_min_total, m.travel_min_total + m.work_min_total)
}

export function ordersPerEngineer(m: Metrics): number | null {
  return share(m.assigned, m.engineers_used)
}

export function loadRange(m: Metrics): LoadRange | null {
  if (m.utilization_by_engineer === null) {
    return null
  }
  const loads = Object.values(m.utilization_by_engineer)
  if (!loads.length) {
    return null
  }
  const total = loads.reduce((sum, load) => sum + load, 0)
  return { least: Math.min(...loads), mean: total / loads.length, most: Math.max(...loads) }
}

export interface Idle {
  count: number
  longest: number
  total: number
}

export function idleVisits(plan: Pick<Plan, 'routes'>): Idle {
  const waits = plan.routes.flatMap((route) => route.stops.map((stop) => stop.wait_min)).filter((wait) => wait >= IDLE_MIN)
  return { count: waits.length, longest: Math.max(0, ...waits), total: waits.reduce((sum, wait) => sum + wait, 0) }
}

export interface PoolSplit {
  own: number
  pool: number
}

export function engineerPool(m: Metrics & { pool_used?: number }): PoolSplit | null {
  if (m.pool_used === undefined) {
    return null
  }
  return { own: m.engineers_used - m.pool_used, pool: m.pool_used }
}

export interface Difference {
  delta: string
  better: boolean | null
}

export function difference(ours: number, base: number, digits: number, higherIsBetter: boolean, percent = false): Difference {
  const scale = percent ? 100 : 1
  const shown = (value: number) => Number((value * scale).toFixed(digits)) / scale
  const delta = signedNumber(shown(ours) - shown(base), digits, percent)
  if (delta === NO_DIFFERENCE) {
    return { delta, better: null }
  }
  return { delta, better: higherIsBetter === shown(ours) > shown(base) }
}

export function signedNumber(value: number, digits: number, percent = false): string {
  const scale = percent ? 100 : 1
  const rounded = Number((value * scale).toFixed(digits))
  if (rounded === 0) {
    return NO_DIFFERENCE
  }

  const style = percent ? 'percent' : 'decimal'
  const format = new Intl.NumberFormat(currentLang(), { style, signDisplay: 'always', minimumFractionDigits: digits, maximumFractionDigits: digits })
  return format.format(rounded / scale)
}

function share(part: number, whole: number): number | null {
  return whole > 0 ? part / whole : null
}

function ratio(part: number, whole: number): Ratio | null {
  return whole > 0 ? { part, whole } : null
}
