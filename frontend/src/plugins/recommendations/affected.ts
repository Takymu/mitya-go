import type { CompareView, DayView, Event, VisitChange } from '../../kernel/types'

export const RECOVERY_TAB = 'recommendations.recovery'
export const RECOVERY_SHIFT_MIN = 15
export const POSTPONE_PREFIX = 'recommendations.postpone.'

export type AffectedKind = Extract<VisitChange['kind'], 'dropped' | 'moved' | 'shifted'> | 'interrupted'

const KIND_ORDER: Record<AffectedKind, number> = { dropped: 0, interrupted: 1, moved: 2, shifted: 3 }

export interface AffectedOrder {
  orderId: string
  kind: AffectedKind
}

export interface PostponedOrder {
  orderId: string
  date: string
}

let recoveryRequested = false
const recoveryListeners = new Set<() => void>()

export function requestRecoveryTab(): void {
  recoveryRequested = true
  for (const listener of recoveryListeners) {
    listener()
  }
}

export function takeRecoveryRequest(): boolean {
  const wanted = recoveryRequested
  recoveryRequested = false
  return wanted
}

export function subscribeRecovery(listener: () => void): () => void {
  recoveryListeners.add(listener)
  return () => {
    recoveryListeners.delete(listener)
  }
}

export function affectedOrders(
  compare: CompareView | null,
  unassignedBefore: readonly string[],
  shiftMin = RECOVERY_SHIFT_MIN,
): AffectedOrder[] {
  if (compare === null) {
    return []
  }
  const before = new Set(unassignedBefore)
  const found = new Map<string, AffectedKind>()
  for (const change of compare.visits) {
    if (before.has(change.order_id) || found.has(change.order_id)) {
      continue
    }
    if (change.kind === 'dropped' || change.kind === 'moved') {
      found.set(change.order_id, change.kind)
      continue
    }
    if (change.kind === 'shifted' && shiftMinutes(change) >= shiftMin) {
      found.set(change.order_id, change.kind)
    }
  }

  return [...found]
    .map(([orderId, kind]) => ({ orderId, kind }))
    .sort((left, right) => KIND_ORDER[left.kind] - KIND_ORDER[right.kind])
}

export function interruptedOrders(day: DayView | null): AffectedOrder[] {
  if (day === null) {
    return []
  }
  const latest = new Map<string, { finish: number; interrupted: boolean }>()
  for (const route of Object.values(day.actual)) {
    for (const visit of route.visits) {
      const before = latest.get(visit.order_id)
      if (before === undefined || visit.finish >= before.finish) {
        latest.set(visit.order_id, { finish: visit.finish, interrupted: !visit.frozen })
      }
    }
  }

  return [...latest]
    .filter(([orderId, visit]) => visit.interrupted && day.pool.includes(orderId))
    .map(([orderId]) => ({ orderId, kind: 'interrupted' }))
}

export function postponedOrders(events: readonly Event[], dayDate: string): PostponedOrder[] {
  const date = nextDate(dayDate)
  const found = new Map<string, PostponedOrder>()
  for (const event of events) {
    if (event.kind !== 'order-postponed' || !event.id.startsWith(POSTPONE_PREFIX)) {
      continue
    }
    const orderId = event.data.order_id
    if (typeof orderId === 'string' && !found.has(orderId)) {
      found.set(orderId, { orderId, date })
    }
  }

  return [...found.values()]
}

export function nextDate(isoDay: string): string {
  const parts = isoDay.split('-')
  if (parts.length !== 3 || parts.some((part) => !/^\d{1,4}$/.test(part))) {
    return ''
  }
  const [year, month, day] = parts.map(Number)
  const date = new Date(Date.UTC(year, month - 1, day + 1))

  return Number.isNaN(date.getTime()) ? '' : date.toISOString().slice(0, 10)
}

function shiftMinutes(change: VisitChange): number {
  const before = change.before
  const after = change.after
  if (before === null || after === null) {
    return 0
  }

  return Math.abs(after.start - before.start)
}
