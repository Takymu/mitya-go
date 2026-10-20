export const RUN = 'emergency-stress.run'
export const REPORT = 'emergency-stress.report'
export const WARN_MIN = 60
export const NORM_MIN = 120

export type Severity = 'good' | 'warn' | 'bad' | 'missing' | 'failed'

export interface StressCell {
  moment: number
  order_id: string
  reaction: number | null
  lost: number
  failure: string | null
}

export interface StressReport {
  plan_id: string | null
  version: number | null
  stale: boolean
  cells: StressCell[]
  worst_at: number | null
  worst_address: string | null
  failed: number
}

export interface StressRow {
  orderId: string
  address: string
  cells: (StressCell | null)[]
}

export interface StressGrid {
  moments: number[]
  rows: StressRow[]
}

export function parseReport(value: unknown): StressReport | null {
  if (!isRecord(value) || !Array.isArray(value.cells) || !value.cells.every(isCell)) {
    return null
  }
  if (value.plan_id !== null && typeof value.plan_id !== 'string') {
    return null
  }
  if (value.version !== null && !isNumber(value.version)) {
    return null
  }
  if (value.worst_at !== null && !isNumber(value.worst_at)) {
    return null
  }
  if (value.worst_address !== null && typeof value.worst_address !== 'string') {
    return null
  }
  if (typeof value.stale !== 'boolean' || !isNumber(value.failed)) {
    return null
  }

  return value as unknown as StressReport
}

export function severityOf(cell: StressCell): Severity {
  if (cell.failure !== null) {
    return 'failed'
  }
  if (cell.reaction === null) {
    return 'missing'
  }
  if (cell.reaction <= WARN_MIN) {
    return 'good'
  }
  if (cell.reaction <= NORM_MIN) {
    return 'warn'
  }

  return 'bad'
}

export function gridOf(report: StressReport, addressOf: (orderId: string) => string): StressGrid {
  const moments = [...new Set(report.cells.map((cell) => cell.moment))].sort((a, b) => a - b)
  const byKey = new Map(report.cells.map((cell) => [`${cell.moment}:${cell.order_id}`, cell]))
  const orderIds = [...new Set(report.cells.map((cell) => cell.order_id))]

  return {
    moments,
    rows: orderIds.map((orderId) => ({
      orderId,
      address: addressOf(orderId),
      cells: moments.map((moment) => byKey.get(`${moment}:${orderId}`) ?? null),
    })),
  }
}

export function worstCell(report: StressReport): StressCell | null {
  if (report.worst_at === null || report.worst_address === null) {
    return null
  }

  return (
    report.cells.find(
      (cell) => cell.failure === null && cell.moment === report.worst_at && cell.order_id === report.worst_address,
    ) ?? null
  )
}

function isCell(value: unknown): value is StressCell {
  return (
    isRecord(value) &&
    isNumber(value.moment) &&
    typeof value.order_id === 'string' &&
    (value.reaction === null || isNumber(value.reaction)) &&
    isNumber(value.lost) &&
    (value.failure === null || typeof value.failure === 'string')
  )
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isNumber(value: unknown): value is number {
  return typeof value === 'number' && Number.isFinite(value)
}
