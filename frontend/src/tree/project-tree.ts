import { tr } from '../i18n/i18n'
import type { Message, Metric, PlanRow, PlanTree } from '../kernel/types'
import { hhmm } from '../time'
import type { TreeFilter } from './tree-settings'

export const PLAN_STATUSES = ['draft', 'selected', 'executing', 'done'] as const
export type PlanStatus = (typeof PLAN_STATUSES)[number]

export const DATE_GROUPS = ['today', 'tomorrow', 'week', 'later', 'earlier'] as const
export type DateGroup = (typeof DATE_GROUPS)[number]

export interface PlanSummary {
  emergencies: number | null
  emergencyTotal: number | null
  placed: number | null
  total: number | null
  engineers: number | null
  km: number | null
}

export interface TreePlan {
  id: string
  name: string
  status: PlanStatus
  baseline: boolean
  running: boolean
  summary: PlanSummary | null
  engine: string | null
  notes?: Message[]
  progress?: number | null
  preview?: boolean
  recommended?: boolean
  stale?: boolean
  edited?: boolean
  recomputed?: boolean
  staleReason?: Message | null
  kind: 'plan' | 'saved' | 'baseline'
}

export interface TreeProject {
  id: string
  title: string
  date: string
  zone: string | null
  zoneTitle: string | null
  plans: TreePlan[]
}

export interface ProjectGroup {
  key: DateGroup | 'all'
  projects: TreeProject[]
}

const DAY_MS = 86_400_000
const DAYS_PER_WEEK = 7
const METERS_PER_KM = 1000
const ISO_DAY = /^\d{4}-\d{2}-\d{2}$/

export function todayIso(now = new Date()): string {
  const month = String(now.getMonth() + 1).padStart(2, '0')
  const day = String(now.getDate()).padStart(2, '0')
  return `${now.getFullYear()}-${month}-${day}`
}

export function dateGroup(date: string, today: string): DateGroup {
  const day = dayNumber(date)
  const now = dayNumber(today)
  if (day === null || now === null) {
    return 'earlier'
  }
  const weekStart = now - mondayOffset(now)

  if (day === now) {
    return 'today'
  }
  if (day === now + 1) {
    return 'tomorrow'
  }
  if (day < weekStart) {
    return 'earlier'
  }

  return day < weekStart + DAYS_PER_WEEK ? 'week' : 'later'
}

export function groupProjects(projects: TreeProject[], today: string, grouped: boolean): ProjectGroup[] {
  const sorted = [...projects].sort(newestFirst)
  if (!grouped) {
    return sorted.length > 0 ? [{ key: 'all', projects: sorted }] : []
  }

  const groups: ProjectGroup[] = []
  for (const key of DATE_GROUPS) {
    const members = sorted.filter((project) => dateGroup(project.date, today) === key)
    if (members.length > 0) {
      groups.push({ key, projects: members })
    }
  }

  return groups.length === 1 ? [{ key: 'all', projects: sorted }] : groups
}

export function splitPlans(plans: TreePlan[], limit: number): { shown: TreePlan[]; hidden: TreePlan[] } {
  const pinned = plans.filter(isPinned)
  const rest = plans.filter((plan) => !isPinned(plan))
  const room = Math.max(0, limit - pinned.length)
  const latest = new Set(rest.slice(rest.length - room))

  const shown = plans.filter((plan) => isPinned(plan) || latest.has(plan))
  const hidden = rest.filter((plan) => !latest.has(plan))

  return { shown, hidden }
}

export function filterProjects(projects: TreeProject[], filter: TreeFilter, today: string): TreeProject[] {
  const { zone, period, status } = filter

  const kept: TreeProject[] = []
  for (const project of projects) {
    if (zone !== null && project.zone !== zone) {
      continue
    }
    if (period !== null && dateGroup(project.date, today) !== period) {
      continue
    }
    const plans = status === null ? project.plans : project.plans.filter((plan) => plan.status === status)
    if (status !== null && plans.length === 0) {
      continue
    }
    kept.push({ ...project, plans })
  }

  return kept
}

export function knownZoneFilter(filter: TreeFilter, projects: TreeProject[]): TreeFilter {
  if (filter.zone === null || projects.some((project) => project.zone === filter.zone)) {
    return filter
  }

  return { ...filter, zone: null }
}

export function kernelDayIds(tree: PlanTree | null): Set<string> {
  const ids = new Set<string>()
  for (const folder of tree?.folders ?? []) {
    for (const node of folder.days) {
      ids.add(node.day.id)
    }
  }
  return ids
}

export function kernelPlanDay(tree: PlanTree | null, planId: string | null): string | null {
  if (planId === null) {
    return null
  }
  for (const folder of tree?.folders ?? []) {
    for (const node of folder.days) {
      if (node.plans.some((row) => row.plan.id === planId)) {
        return node.day.id
      }
    }
  }
  return null
}

export function fromKernelTree(tree: PlanTree): TreeProject[] {
  const projects: TreeProject[] = []
  for (const folder of tree.folders) {
    for (const { day, plans } of folder.days) {
      projects.push({ id: day.id, title: day.title, date: day.date, zone: day.folder, zoneTitle: day.folder, plans: distinctNames(plans.map(kernelPlan)) })
    }
  }

  return projects
}

function distinctNames(plans: TreePlan[]): TreePlan[] {
  const counts = new Map<string, number>()
  return plans.map((plan) => {
    const seen = (counts.get(plan.name) ?? 0) + 1
    counts.set(plan.name, seen)
    return seen === 1 ? plan : { ...plan, name: `${plan.name} (${seen})` }
  })
}

function kernelPlan({ plan, metrics, recommended, stale, edited, stale_reason, recomputed }: PlanRow): TreePlan {
  return {
    id: plan.id,
    name: plan.name.trim() || tr('ui.tree.plan.unnamed', { time: hhmm(plan.planned_from) }),
    status: PLAN_STATUSES.find((status) => status === plan.status) ?? 'draft',
    baseline: plan.origin === 'baseline' || plan.engine.startsWith('engine-baseline@'),
    running: false,
    summary: kernelSummary(metrics),
    engine: plan.engine || null,
    notes: plan.notes,
    recommended,
    stale,
    edited,
    recomputed,
    staleReason: stale_reason,
    kind: 'plan',
  }
}

export function kernelSummary(metrics: Metric[]): PlanSummary | null {
  if (metrics.length === 0) {
    return null
  }
  const value = (key: string) => metrics.find((metric) => metric.key === key)?.value ?? null
  const meters = value('kernel.distance')

  return {
    emergencies: value('coverage-tiers.emergency') ?? value('coverage-tiers.emergencies'),
    emergencyTotal: null,
    placed: value('kernel.placed'),
    total: null,
    engineers: value('kernel.engineers'),
    km: meters === null ? null : meters / METERS_PER_KM,
  }
}

function isPinned(plan: TreePlan): boolean {
  return plan.running || plan.baseline || plan.status === 'selected' || plan.status === 'executing'
}

function newestFirst(a: TreeProject, b: TreeProject): number {
  return b.date.localeCompare(a.date) || a.title.localeCompare(b.title, 'ru')
}

function dayNumber(date: string): number | null {
  if (!ISO_DAY.test(date)) {
    return null
  }
  const time = Date.parse(`${date}T00:00:00Z`)

  return Number.isNaN(time) ? null : Math.round(time / DAY_MS)
}

function mondayOffset(day: number): number {
  const weekday = new Date(day * DAY_MS).getUTCDay()
  return (weekday + 6) % DAYS_PER_WEEK
}
