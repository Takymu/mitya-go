import type { SimEvent } from '../sim'
import type { Metrics } from '../types'

export type TrayLevel = 'calm' | 'attention' | 'problem'

const OUTSIDE_PLAN: SimEvent['status'][] = ['running', 'rejected']

export function unservedEmergencies(metrics: Metrics, events: SimEvent[]): number {
  const outside = events.filter((item) => item.event.type === 'urgent_order' && OUTSIDE_PLAN.includes(item.status))

  return metrics.urgent_total - metrics.urgent_assigned + outside.length
}

export function trayLevel(metrics: Metrics, events: SimEvent[]): TrayLevel {
  if (unservedEmergencies(metrics, events) > 0) {
    return 'problem'
  }
  if (metrics.assigned < metrics.orders_total || (metrics.rescheduled ?? 0) > 0) {
    return 'attention'
  }

  return 'calm'
}
