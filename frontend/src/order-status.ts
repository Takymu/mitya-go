import { tr } from './i18n/i18n'
import { departureMin, hhmm, minutes } from './time'
import type { Stop } from './types'

export type OrderStatus = 'assigned' | 'sent' | 'enroute' | 'working' | 'done' | 'overdue' | 'cancelled'

export type StepState = 'done' | 'current' | 'todo'

export interface VisitStep {
  key: 'sent' | 'enroute' | 'working' | 'done'
  label: string
  time: string | null
  at: number
  state: StepState
  note: string | null
}

type StepDraft = Omit<VisitStep, 'state' | 'note'>

export function orderStatus(stop: Stop, now: number | null, cancelled = false): OrderStatus {
  if (cancelled) {
    return 'cancelled'
  }
  if (now === null) {
    return 'assigned'
  }
  const start = minutes(stop.start)

  if (now >= minutes(stop.finish)) {
    return 'done'
  }
  if (now >= start) {
    return 'working'
  }
  if (stop.late_min > 0 && now >= start - stop.late_min) {
    return 'overdue'
  }
  if (now >= departureMin(stop)) {
    return 'enroute'
  }
  return 'sent'
}

export function orderStatusLabel(status: OrderStatus): string {
  return tr(`ui.day.status.${status}`)
}

export function visitSteps(stop: Stop, now: number | null): VisitStep[] {
  const drafts = draftSteps(stop, now === null)
  if (now === null) {
    return drafts.map((step) => ({ ...step, state: 'todo', note: null }))
  }
  const current = currentIndex(drafts, now)
  const finished = drafts[current].key === 'done'

  return drafts.map((step, i) => {
    if (i < current || (finished && i === current)) {
      return { ...step, state: 'done', note: null }
    }
    if (i === current) {
      return { ...step, state: 'current', note: liveNote(step.key, stop, now) }
    }
    return { ...step, state: 'todo', note: null }
  })
}

function draftSteps(stop: Stop, draft: boolean): StepDraft[] {
  return [
    { key: 'sent', label: orderStatusLabel(draft ? 'assigned' : 'sent'), time: null, at: -Infinity },
    { key: 'enroute', label: orderStatusLabel('enroute'), time: hhmm(departureMin(stop)), at: departureMin(stop) },
    { key: 'working', label: orderStatusLabel('working'), time: stop.start, at: minutes(stop.start) },
    { key: 'done', label: orderStatusLabel('done'), time: stop.finish, at: minutes(stop.finish) },
  ]
}

function liveNote(key: VisitStep['key'], stop: Stop, now: number): string | null {
  switch (key) {
    case 'sent':
      return tr('ui.day.step.departs', { time: hhmm(departureMin(stop)) })
    case 'enroute':
      return now >= minutes(stop.arrival) ? tr('ui.day.step.waits', { time: stop.start }) : tr('ui.day.step.arrives', { time: stop.arrival })
    case 'working':
      return tr('ui.day.step.onsite', { time: stop.finish })
    default:
      return null
  }
}

function currentIndex(steps: StepDraft[], now: number): number {
  let index = 0
  steps.forEach((step, i) => {
    if (step.at <= now) {
      index = i
    }
  })
  return index
}
