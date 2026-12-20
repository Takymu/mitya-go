import { ordersById } from '../derive'
import { tr } from '../i18n/i18n'
import type { DriftView } from '../kernel/types'
import { effectiveTier } from '../labels'
import { describeEvent, eventKindTitle, type SimEvent } from '../sim'
import type { Plan, PlanEvent, Scenario } from '../types'

export type AlertGroup = 'decision' | 'problems' | 'journal'

export type AlertTone = 'decision' | 'bad' | 'warn' | 'info'

export type AlertTarget = { kind: 'order'; id: string } | { kind: 'engineer'; id: string } | { kind: 'drift'; id: string }

export interface DayAlert {
  id: string
  tone: AlertTone
  title: string
  text: string
  time?: string
  target?: AlertTarget
  busy?: boolean
}

export interface AlertSection {
  group: AlertGroup
  alerts: DayAlert[]
}

export interface AlertInput {
  plan: Plan | null
  scenario: Scenario | null
  review: PlanEvent | null
  events: SimEvent[]
  drift?: DriftView | null
}

const URGENT_TIER = 1

export function dayAlerts({ plan, scenario, review, events, drift = null }: AlertInput): AlertSection[] {
  if (!scenario) {
    return []
  }

  const decision = [...(review ? [decisionAlert(review, scenario)] : []), ...(drift ? [driftAlert(drift)] : [])]
  const sections: AlertSection[] = [
    { group: 'decision', alerts: decision },
    { group: 'problems', alerts: plan ? planAlerts(plan, scenario) : [] },
    { group: 'journal', alerts: journalAlerts(events, review, scenario) },
  ]

  return sections.filter((section) => section.alerts.length > 0)
}

export function driftAlert(drift: DriftView): DayAlert {
  return {
    id: `drift:${drift.plan.id}`,
    tone: 'decision',
    title: tr('ui.day.drift.title'),
    text: tr(drift.reason),
    target: { kind: 'drift', id: drift.plan.id },
  }
}

export function eventTarget(event: PlanEvent): AlertTarget | undefined {
  if (event.type === 'urgent_order' || event.type === 'new_order') {
    return { kind: 'order', id: event.order.id }
  }
  if (event.type === 'engineer_unavailable' || event.type === 'engineer_delayed') {
    return { kind: 'engineer', id: event.engineer_id }
  }
  return undefined
}

function decisionAlert(event: PlanEvent, scenario: Scenario): DayAlert {
  return {
    id: `decision:${event.type}:${event.time}`,
    tone: 'decision',
    title: tr('ui.day.alert.decision'),
    text: tr('ui.day.alert.event', { kind: eventKindTitle(event.type), what: describeEvent(event, scenario) }),
    time: event.time,
    target: eventTarget(event),
  }
}

function planAlerts(plan: Plan, scenario: Scenario): DayAlert[] {
  const orders = ordersById(scenario)
  const urgent = plan.unassigned.filter((item) => orders[item.order_id] && effectiveTier(orders[item.order_id]) === URGENT_TIER)
  const rest = plan.unassigned.filter((item) => !urgent.includes(item))
  const late = plan.routes.flatMap((route) => route.stops).filter((stop) => stop.late_min > 0)
  const alerts: DayAlert[] = urgent.map((item) => ({
    id: `urgent:${item.order_id}`,
    tone: 'bad',
    title: tr('ui.day.alert.urgent'),
    text: item.order_id,
    target: { kind: 'order', id: item.order_id },
  }))

  if (rest.length > 0) {
    alerts.push({
      id: 'unplaced',
      tone: 'warn',
      title: tr('ui.day.alert.unplaced'),
      text: tr('ui.day.alert.orders', { count: rest.length }),
      target: { kind: 'order', id: rest[0].order_id },
    })
  }
  const lateRisk = plan.metrics.late_risk
  if (lateRisk !== null && lateRisk > 0) {
    alerts.push({
      id: 'late',
      tone: 'warn',
      title: tr('ui.day.alert.late'),
      text: tr('ui.day.alert.orders', { count: lateRisk }),
      target: late[0] ? { kind: 'order', id: late[0].order_id } : undefined,
    })
  }

  return alerts
}

function journalAlerts(events: SimEvent[], review: PlanEvent | null, scenario: Scenario): DayAlert[] {
  const shown = events.filter((item) => inJournal(item, review))

  return shown.map((item) => journalAlert(item, scenario)).reverse()
}

function inJournal(item: SimEvent, review: PlanEvent | null): boolean {
  if (item.status === 'running') {
    return review === null
  }
  if (item.status === 'rejected') {
    return item.summary !== undefined
  }
  return item.status === 'done' || item.status === 'failed'
}

function journalAlert(item: SimEvent, scenario: Scenario): DayAlert {
  const { event } = item
  const outcome = outcomeText(item)
  const what = item.status === 'done' && item.placed ? null : describeEvent(event, scenario)

  return {
    id: `event:${item.id}`,
    tone: item.status === 'failed' ? 'bad' : 'info',
    title: eventKindTitle(event.type),
    text: what && outcome ? tr('ui.day.alert.outcome', { what, outcome }) : (what ?? outcome ?? ''),
    time: event.time,
    target: eventTarget(event),
    busy: item.status === 'running',
  }
}

function outcomeText(item: SimEvent): string | null {
  switch (item.status) {
    case 'running':
      return tr('ui.day.alert.rebuilding')
    case 'failed':
      return tr('ui.day.alert.failed', { reason: item.error ?? '' })
    case 'rejected':
      return tr('ui.day.alert.kept')
    default:
      return appliedText(item)
  }
}

function appliedText(item: SimEvent): string | null {
  const parts = [item.placed ?? item.summary?.added, item.changes && tr('ui.day.changes.count', { count: item.changes.count })].filter(Boolean)
  return parts.length > 0 ? parts.join('. ') : null
}
