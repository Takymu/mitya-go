export const SCAN = 'emergency-stress.scan'

export interface StressMoment {
  at: number
  address: string
  reaction_min: number | null
  engineer: string | null
  lost_orders: string[]
}

export interface StressReport {
  checked: number
  reaction_median_min: number
  reaction_p90_min: number
  within_norm: number
  lost_orders: number
  worst: StressMoment[]
}

export function parseReport(result: string | null): StressReport | null {
  let value: unknown
  try {
    value = JSON.parse(result ?? 'null')
  } catch {
    return null
  }
  if (!isRecord(value) || !Array.isArray(value.worst) || !value.worst.every(isMoment)) {
    return null
  }
  const numbers = [value.checked, value.reaction_median_min, value.reaction_p90_min, value.within_norm, value.lost_orders]

  return numbers.every(isNumber) ? (value as unknown as StressReport) : null
}

function isMoment(value: unknown): value is StressMoment {
  return (
    isRecord(value) &&
    isNumber(value.at) &&
    typeof value.address === 'string' &&
    (value.reaction_min === null || isNumber(value.reaction_min)) &&
    (value.engineer === null || typeof value.engineer === 'string') &&
    Array.isArray(value.lost_orders) &&
    value.lost_orders.every((id) => typeof id === 'string')
  )
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value)
}
