import type { DayNode, FieldStatus as KernelFieldStatus, EngineerView, Message, OrderView, PlanTree, Route, Visit, VisitChange, Window } from '../../kernel/types'

export const STAGES = ['departed', 'arrived', 'finished'] as const
export type Stage = (typeof STAGES)[number]
export type PushStatus = Stage | 'interrupted'

export type MarkState = 'sending' | 'sent' | 'failed'

export interface Mark {
  atS: number
  requestId: string
  state: MarkState
  reason?: Message | null
}

export type OrderMarks = Partial<Record<Stage, Mark>>
export type Marks = Record<string, OrderMarks>

export interface DayRow {
  visit: Visit
  order: OrderView | null
  marks: OrderMarks
  finished: boolean
  interrupted: boolean
}

export type StepState = 'done' | 'next' | 'later' | 'sending' | 'failed'

export interface Step {
  stage: Stage
  state: StepState
  minute: number
  reason?: Message | null
}

export type ChangeKind = 'added' | 'removed' | 'shifted' | 'reordered'

export interface RouteChange {
  orderId: string
  kind: ChangeKind
  before: number | null
  after: number | null
}

const SECONDS_PER_MINUTE = 60
const EMPTY_ORDERS: ReadonlySet<string> = new Set()
const MINUTES_PER_HOUR = 60
const CLOCK_TIME = /^(\d{1,2}):(\d{2})$/
export const DAY_SECONDS = 86_400

export function dayRows(
  route: Route | undefined,
  orders: OrderView[],
  actual: Route | undefined,
  marks: Marks,
  status: KernelFieldStatus | null = null,
  interruptedOrders: ReadonlySet<string> = EMPTY_ORDERS,
): DayRow[] {
  if (route === undefined) {
    return []
  }
  const byId = new Map(orders.map((order) => [order.id, order]))
  const finished = new Map((actual?.visits ?? []).filter((visit) => visit.finished).map((visit) => [visit.order_id, visit]))
  const attempts = new Map((actual?.visits ?? []).map((visit) => [visit.order_id, visit]))

  return route.visits.map((visit) => {
    const own = { ...marks[visit.order_id] }
    const completed = finished.get(visit.order_id)
    const stage = completed !== undefined ? 'finished' : status?.order_id === visit.order_id ? status.status : null
    const interrupted = !visit.finished && (interruptedOrders.has(visit.order_id) || stage === 'interrupted')
    const confirmed = STAGES.findIndex((step) => step === stage || (step === 'arrived' && stage === 'started'))
    for (let index = 0; index <= confirmed; index += 1) {
      const step = STAGES[index]
      if (own[step]?.state === 'sent') {
        continue
      }
      const attempt = completed ?? attempts.get(visit.order_id)
      const minutes = attempt === undefined ? null : [attempt.depart, attempt.arrive, attempt.finish]
      const atS = minutes === null ? (status?.t_s ?? 0) : minutes[index] * SECONDS_PER_MINUTE
      own[step] = { atS, requestId: 'field', state: 'sent' }
    }
    return { visit, order: byId.get(visit.order_id) ?? null, marks: own, finished: own.finished?.state === 'sent', interrupted }
  })
}

export function currentIndex(rows: DayRow[]): number {
  return rows.findIndex((row) => !row.finished && !row.interrupted)
}

export function steps(row: DayRow): Step[] {
  const planned: Record<Stage, number> = { departed: row.visit.depart, arrived: row.visit.arrive, finished: row.visit.finish }
  let blocked = false

  return STAGES.map((stage) => {
    const mark = row.marks[stage]
    if (mark !== undefined) {
      blocked = blocked || mark.state !== 'sent'
      return { stage, state: markStep(mark.state), minute: Math.floor(mark.atS / SECONDS_PER_MINUTE), reason: mark.reason }
    }
    const state: StepState = blocked ? 'later' : 'next'
    blocked = true
    return { stage, state, minute: planned[stage] }
  })
}

export function stampFor(clockS: number, marks: Marks, lastStatusS = -1): number | null {
  let latest = lastStatusS
  for (const own of Object.values(marks)) {
    for (const mark of Object.values(own)) {
      latest = Math.max(latest, mark?.atS ?? -1)
    }
  }

  const stamp = Math.max(clockS, latest + 1)
  return stamp >= 0 && stamp < DAY_SECONDS ? stamp : null
}

export function canPress(clockS: number | null, shift: Window | null): boolean {
  if (clockS === null || clockS < 0 || clockS >= DAY_SECONDS) {
    return false
  }

  return shift === null || clockS >= shift.start * SECONDS_PER_MINUTE
}

export function lateMinutes(row: DayRow, clockS: number): number {
  if (row.marks.arrived?.state === 'sent') {
    return 0
  }

  return Math.max(0, Math.floor(clockS / SECONDS_PER_MINUTE) - row.visit.arrive)
}

export function routeChanges(visits: VisitChange[], engineerId: string): RouteChange[] {
  const changes: RouteChange[] = []
  for (const visit of visits) {
    const kind = changeKind(visit, engineerId)
    if (kind === null) {
      continue
    }
    changes.push({ orderId: visit.order_id, kind, before: visit.before?.start ?? null, after: visit.after?.start ?? null })
  }

  return changes.sort((a, b) => (a.after ?? a.before ?? 0) - (b.after ?? b.before ?? 0))
}

export function latestDay(tree: PlanTree): string | null {
  const days: DayNode[] = tree.folders.flatMap((folder) => folder.days)
  let latest: DayNode | null = null
  for (const node of days) {
    if (latest === null || dayRank(node) >= dayRank(latest)) {
      latest = node
    }
  }

  return latest?.day.id ?? null
}

export function nextDay(tree: PlanTree, date: string): string | null {
  const days = tree.folders.flatMap((folder) => folder.days)
    .filter((node) => node.day.date > date && node.plans.length > 0)
    .sort((a, b) => a.day.date.localeCompare(b.day.date))

  return days[0]?.day.id ?? null
}

function dayRank(node: DayNode): string {
  const running = node.day.fields.clock_s === undefined ? 0 : 1

  return `${running}.${node.day.date}`
}

export function shiftOf(engineer: EngineerView): Window | null {
  const start = minuteOf(engineer.fields.shift_start)
  const end = minuteOf(engineer.fields.shift_end)
  if (start === null || end === null) {
    return engineer.window
  }

  return { start, end }
}

function minuteOf(value: unknown): number | null {
  if (typeof value === 'number') {
    return value
  }
  const match = typeof value === 'string' ? CLOCK_TIME.exec(value) : null

  return match === null ? null : Number(match[1]) * MINUTES_PER_HOUR + Number(match[2])
}

function markStep(state: MarkState): StepState {
  if (state === 'sent') {
    return 'done'
  }

  return state
}

function changeKind(visit: VisitChange, engineerId: string): ChangeKind | null {
  const joins = visit.target === engineerId && visit.source !== engineerId
  const leaves = visit.source === engineerId && visit.target !== engineerId
  if ((visit.kind === 'placed' || visit.kind === 'moved') && joins) {
    return 'added'
  }
  if ((visit.kind === 'dropped' || visit.kind === 'moved') && leaves) {
    return 'removed'
  }
  if (visit.target !== engineerId) {
    return null
  }
  if (visit.kind === 'shifted') {
    return 'shifted'
  }

  return visit.kind === 'reordered' ? 'reordered' : null
}
