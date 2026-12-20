import { tr, subscribe } from './i18n/i18n'
import { formatNumber } from './i18n/format'
import type { Candidate, CandidateReasonCode, Engineer, EventKind, Objective, Order, ReasonCode, Skill, Transport, VariantKey } from './types'
import type { ColorMode } from './colors'

type ShownReason = ReasonCode | 'REQUIRED_CONFLICT' | 'POSTPONED'

function translated<K extends string | number>(group: string, keys: readonly K[]): Record<K, string> {
  const labels = {} as Record<K, string>
  for (const key of keys) {
    Object.defineProperty(labels, key, { enumerable: true, get: () => tr(`ui.labels.${group}.${keyName(key)}`) })
  }
  return labels
}

function keyName(key: string | number): string {
  return String(key).toLowerCase().replaceAll('_', '-')
}

const SKILLS: Skill[] = ['local', 'connection', 'emergency']
const TRANSPORTS: Transport[] = ['car', 'foot', 'bike', 'public']
const REASONS: ShownReason[] = ['NO_SKILL', 'NO_TRANSPORT', 'NO_EQUIPMENT', 'SHIFT_MISMATCH', 'UNREACHABLE', 'CAPACITY', 'NO_COORDS', 'CANCELLED', 'ENGINEER_UNAVAILABLE', 'MANUAL', 'REQUIRED_CONFLICT', 'POSTPONED']
const CANDIDATE_REASONS: CandidateReasonCode[] = ['LOCKED', 'ENGINEER_UNAVAILABLE', 'NO_SKILL', 'NO_TRANSPORT', 'NO_EQUIPMENT', 'WINDOW', 'SHIFT', 'LUNCH', 'CAPACITY']
const TIERS = [1, 2, 3]
const VARIANTS: (VariantKey | 'reserve')[] = ['min_engineers', 'min_distance', 'balanced', 'rating_priority', 'reserve']
const EVENT_KINDS: EventKind[] = ['urgent_order', 'new_order', 'cancel_order', 'engineer_unavailable', 'engineer_delayed']

export const SKILL_RU: Record<Skill, string> = translated('skill', SKILLS)

export const TRANSPORT_RU: Record<Transport, string> = translated('transport', TRANSPORTS)

export const SKILL_SHORT: Record<Skill, string> = translated('skill-short', SKILLS)

export const REASON_LABEL: Record<ReasonCode, string> = translated('reason', REASONS)

export const REASON_IS_RULE: Record<ReasonCode, boolean> = {
  NO_SKILL: true,
  NO_TRANSPORT: true,
  NO_EQUIPMENT: true,
  SHIFT_MISMATCH: true,
  UNREACHABLE: true,
  CAPACITY: false,
  NO_COORDS: true,
  CANCELLED: true,
  ENGINEER_UNAVAILABLE: false,
  MANUAL: true,
}

export const CANDIDATE_REASON: Record<CandidateReasonCode, string> = translated('candidate-reason', CANDIDATE_REASONS)

export const engineerName = (engineers: Engineer[], id: string) => engineers.find((e) => e.id === id)?.name ?? id

export const candidateDeltaKm = (row: Candidate) => row.total_delta_km ?? row.added_km ?? 0

export const shiftedVisits = (row: Candidate) => tr('ui.labels.shifted-visits', { count: row.shifted.length })

export function shortReason(code: ReasonCode, order: Order): string {
  return tr(`ui.labels.reason-text.${keyName(code)}`, {
    skill: SKILL_RU[order.skill].toLowerCase(),
    transport: order.required_transport ? TRANSPORT_RU[order.required_transport] : tr('ui.labels.transport.any'),
    start: order.window_start,
    end: order.window_end,
    duration: order.duration_min,
  })
}

export function effectiveTier(order: Order): number {
  return order.priority === 'urgent' ? 1 : order.priority_tier
}

export const TIER_LABEL: Record<number, string> = translated('tier', TIERS)

export const TIER_NAME: Record<number, string> = translated('tier-name', TIERS)

export function plural(count: number, one: string, few: string, many: string): string {
  const mod10 = count % 10
  const mod100 = count % 100
  if (mod10 === 1 && mod100 !== 11) {
    return one
  }
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 10 || mod100 >= 20)) {
    return few
  }
  return many
}

export function humanizeCodes(text: string): string {
  return text.replace(/«(local|connection|emergency|car|foot|bike|public)»/g, (_, code: string) => {
    if (code in SKILL_RU) {
      return `«${SKILL_RU[code as Skill]}»`
    }
    return `«${TRANSPORT_RU[code as Transport]}»`
  })
}

export const OBJECTIVE_LABEL: Record<Objective, string> = translated('objective', ['auto', 'min_engineers', 'min_distance', 'balanced', 'rating_priority'])

export const percent = (part: number, whole: number) => (whole ? Math.round((part / whole) * 100) : 0)

export function km(value: number, digits = 1): string {
  return formatNumber(value, digits)
}

export function signed(value: number, digits = 1): string {
  const rounded = Number(value.toFixed(digits))
  if (rounded === 0) {
    return '±0'
  }
  return (rounded > 0 ? '+' : '−') + km(Math.abs(rounded), digits)
}

export type ScheduleView = 'gantt' | 'routes' | 'both'

const SCHEDULE_VIEW_KEYS: ScheduleView[] = ['gantt', 'routes', 'both']

export let SCHEDULE_VIEWS: [ScheduleView, string][] = scheduleViews()

export const COLOR_MODE_RU: Record<ColorMode, string> = translated('color-mode', ['engineer', 'office', 'transport'])

export let MINE_TITLE = tr('ui.labels.mine-title')

export const VARIANT_TITLE: Record<string, string> = translated('variant-title', VARIANTS) satisfies Record<VariantKey, string>

export const VARIANT_NOTE: Record<string, string> = translated('variant-note', VARIANTS) satisfies Record<VariantKey, string>

export const VARIANT_ORDER = ['min_engineers', 'min_distance', 'balanced']

export const EVENT_KIND_TITLE: Record<EventKind, string> = translated('event-kind', EVENT_KINDS)

function scheduleViews(): [ScheduleView, string][] {
  return SCHEDULE_VIEW_KEYS.map((key) => [key, tr(`ui.labels.schedule-view.${key}`)])
}

subscribe(() => {
  SCHEDULE_VIEWS = scheduleViews()
  MINE_TITLE = tr('ui.labels.mine-title')
})
