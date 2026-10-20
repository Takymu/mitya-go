import { useCallback, useEffect, useMemo, useState } from 'react'

import { api } from '../api'
import { usePlanTree } from '../data/hooks'
import { useLastCompute } from '../data/last-compute'
import type { Translator } from '../i18n/i18n'
import { useT } from '../i18n/I18nProvider'
import { useEditor, type EditorContextValue } from '../shell/editor-context'
import type { Metrics, SavedPlan, ScenarioBrief } from '../types'
import { folderOf, useFolders } from './folders'
import { fromKernelTree, todayIso, type PlanStatus, type PlanSummary, type TreePlan, type TreeProject } from './project-tree'
import { storedValue } from './stored-value'

export interface Projects {
  projects: TreeProject[]
  currentId: string
  currentPlanId: string | null
  today: string
  fromKernel: boolean
  open: (plan: TreePlan) => void
  hover: (plan: TreePlan | null) => void
  refreshSaved: () => void
  recent: TreeProject[]
}

const RECENT_KEY = 'tree-recent'
const RECENT_LIMIT = 5
const RUN_PREFIX = 'run:'
const SAVED_PREFIX = 'saved:'
const VARIANT_KEYS = ['rating_priority', 'min_engineers', 'min_distance', 'balanced']

const recentIds = storedValue(RECENT_KEY, parseRecent)

export function useProjects(): Projects {
  const editor = useEditor()
  const t = useT()
  const { dayId, plan, actions, setHoverPlan, live, job } = editor
  const { setPeekKey } = live
  const tree = usePlanTree()
  const last = useLastCompute()
  const [saved, refreshSaved] = useSavedPlans(editor)
  const recent = recentIds.use()
  const runEnded = job === null
  const kernelRun = last?.state === 'running' && last.dayId === dayId ? last : null

  useEffect(() => {
    if (runEnded) {
      setPeekKey(null)
    }
  }, [runEnded, setPeekKey])

  const kernelProjects = useMemo(() => {
    const projects = tree.state === 'ready' && tree.data ? fromKernelTree(tree.data) : []
    if (kernelRun === null) {
      return projects
    }
    return projects.map((project) =>
      project.id === dayId
        ? { ...project, plans: [...project.plans, { ...planRow(`${RUN_PREFIX}kernel`, t('ui.tree.plan.running'), 'draft', null), running: true, progress: kernelRun.progress }] }
        : project,
    )
  }, [tree.state, tree.data, kernelRun, dayId, t])
  const fromKernel = kernelProjects.some((project) => project.id === dayId)
  const legacyProjects = stageOneProjects(editor, saved, t)
  const kernelIds = new Set(kernelProjects.map((project) => project.id))
  const projects = kernelProjects.length > 0 ? [...kernelProjects, ...legacyProjects.filter((project) => !kernelIds.has(project.id))] : legacyProjects

  const open = (item: TreePlan) => {
    if (item.running) {
      return
    }
    if (item.baseline) {
      void actions.openPlan(item.id)
      return
    }
    const savedPlan = saved.find((entry) => savedId(entry) === item.id)
    if (savedPlan !== undefined) {
      void actions.openSaved(savedPlan)
      return
    }
    if (fromKernel) {
      void actions.openPlan(item.id)
      return
    }
    actions.selectForExecution(item.id)
  }

  const hover = (item: TreePlan | null) => {
    if (item?.running) {
      setPeekKey(item.id.startsWith(RUN_PREFIX) ? item.id.slice(RUN_PREFIX.length) : null)
      return
    }
    setPeekKey(null)
    const previewable = item !== null && item.kind === 'plan' && item.id !== plan?.id
    setHoverPlan(previewable ? item.id : null)
  }

  return {
    projects,
    currentId: dayId,
    currentPlanId: plan?.id ?? null,
    today: todayIso(),
    fromKernel,
    open,
    hover,
    refreshSaved,
    recent: recentProjects(projects, recent, dayId),
  }
}

export function useCurrentFolderId(): string {
  const { days, dayId } = useEditor()
  const tree = usePlanTree()
  const folderState = useFolders()
  const kernelDay = tree.data?.folders.flatMap((folder) => folder.days).find((node) => node.day.id === dayId)?.day
  const zone = kernelDay ? kernelDay.folder : days.find((day) => day.id === dayId)?.office || null

  return folderOf(folderState, { id: dayId, zone })
}

export function isComparable(plan: TreePlan): boolean {
  return plan.kind === 'plan' && !plan.running
}

export function useBaselinePlan(planId: string | null, enabled: boolean): TreePlan | null {
  const t = useT()
  const [baseline, setBaseline] = useState<{ planId: string; id: string; name: string | null; metrics: Metrics } | null>(null)

  useEffect(() => {
    if (!enabled || planId === null) {
      return
    }
    let cancelled = false
    api
      .materializeBaseline(planId)
      .then((response) => !cancelled && setBaseline({ planId, id: response.optimized.id, name: response.optimized.name || null, metrics: response.optimized.metrics }))
      .catch(() => !cancelled && setBaseline(null))
    return () => {
      cancelled = true
    }
  }, [planId, enabled])

  if (!enabled || baseline === null || baseline.planId !== planId) {
    return null
  }

  return { ...planRow(baseline.id, baseline.name ?? t('ui.tree.plan.baseline-name'), 'draft', summaryOf(baseline.metrics)), baseline: true }
}

function stageOneProjects(editor: EditorContextValue, saved: SavedPlan[], t: Translator): TreeProject[] {
  const { days, dayId } = editor
  const current = currentPlans(editor, saved, t)
  const zoneTitles = shortestNameByOffice(days)

  return days.map((day: ScenarioBrief) => ({
    id: day.id,
    title: day.name,
    date: day.date,
    zone: day.office || null,
    zoneTitle: zoneTitles.get(day.office) ?? null,
    plans: day.id === dayId ? current : [],
  }))
}

function shortestNameByOffice(days: ScenarioBrief[]): Map<string, string> {
  const names = new Map<string, string>()
  for (const day of days) {
    const known = names.get(day.office)
    if (day.office && (known === undefined || day.name.length < known.length)) {
      names.set(day.office, day.name)
    }
  }

  return names
}

function currentPlans({ plan, variants, mine, job, simTouched }: EditorContextValue, saved: SavedPlan[], t: Translator): TreePlan[] {
  const statusOf = (id: string): PlanStatus => {
    if (id !== plan?.id) {
      return 'draft'
    }
    return simTouched ? 'executing' : 'selected'
  }
  const rows: TreePlan[] = saved.map((entry) => ({ ...planRow(savedId(entry), entry.name, 'draft', summaryOf(entry.metrics)), kind: 'saved' }))
  for (const variant of variants) {
    rows.push(planRow(variant.plan_id, variant.name || variantTitle(t, variant.key, variant.title), statusOf(variant.plan_id), summaryOf(variant.metrics)))
  }

  if (mine && !rows.some((row) => row.id === mine.planId)) {
    const name = (plan?.id === mine.planId ? plan.name : null) || mine.title || t('ui.tree.plan.mine')
    rows.push(planRow(mine.planId, name, statusOf(mine.planId), summaryOf(mine.metrics)))
  }
  if (plan && plan.kind !== 'baseline' && !rows.some((row) => row.id === plan.id)) {
    const name = plan.name || (plan.origin === 'event' ? t('ui.tree.plan.event') : t('ui.tree.plan.current'))
    rows.push(planRow(plan.id, name, statusOf(plan.id), summaryOf(plan.metrics)))
  }
  if (job?.kind === 'plan') {
    rows.push(...runningRows(job.expected, job.byVariant, job.budgetS, t))
  }

  return rows
}

function runningRows(
  expected: string[],
  progress: NonNullable<EditorContextValue['job']>['byVariant'],
  budgetS: number,
  t: Translator,
): TreePlan[] {
  const keys = expected.length > 0 ? expected : [Object.keys(progress)[0] ?? '']

  return keys.map((key) => {
    const step = progress[key]
    const summary = step ? { emergencies: null, emergencyTotal: null, placed: step.assigned, total: step.total, engineers: step.engineers_used, km: step.distance_km } : null
    const share = step ? Math.min(step.elapsed_s / Math.max(budgetS, 1), 1) : 0
    return { ...planRow(`${RUN_PREFIX}${key}`, variantTitle(t, key, t('ui.tree.plan.running')), 'draft', summary), running: true, progress: share }
  })
}

function variantTitle(t: Translator, key: string, fallback: string): string {
  return VARIANT_KEYS.includes(key) ? t(`ui.tree.variant.${key}`) : fallback
}

function planRow(id: string, name: string, status: PlanStatus, summary: PlanSummary | null): TreePlan {
  return { id, name, status, baseline: false, running: false, summary, engine: null, kind: 'plan' }
}

function summaryOf(metrics: Metrics): PlanSummary {
  return {
    emergencies: metrics.urgent_total > 0 ? metrics.urgent_assigned : null,
    emergencyTotal: metrics.urgent_total,
    placed: metrics.assigned,
    total: metrics.orders_total,
    engineers: metrics.engineers_used,
    km: metrics.distance_total_km,
  }
}

function savedId(entry: SavedPlan): string {
  return `${SAVED_PREFIX}${entry.id}`
}

function useSavedPlans({ dayId, plan, actions }: EditorContextValue): [SavedPlan[], () => void] {
  const [saved, setSaved] = useState<{ dayId: string; items: SavedPlan[] }>({ dayId, items: [] })
  const [version, setVersion] = useState(0)
  const planId = plan?.id ?? null
  const { listSaved } = actions
  const refresh = useCallback(() => setVersion((value) => value + 1), [])

  useEffect(() => {
    let cancelled = false
    listSaved()
      .then((items) => !cancelled && setSaved({ dayId, items }))
      .catch(() => !cancelled && setSaved({ dayId, items: [] }))
    return () => {
      cancelled = true
    }
  }, [dayId, planId, version])

  return [saved.dayId === dayId ? saved.items : [], refresh]
}

export function useRememberRecent(dayId: string) {
  useEffect(() => {
    if (dayId === '') {
      return
    }
    const rest = recentIds.read().filter((id) => id !== dayId)
    recentIds.write([dayId, ...rest].slice(0, RECENT_LIMIT))
  }, [dayId])
}

function recentProjects(projects: TreeProject[], recent: string[], currentId: string): TreeProject[] {
  const order = [currentId, ...recent.filter((id) => id !== currentId)]
  const known = order.map((id) => projects.find((project) => project.id === id)).filter((project) => project !== undefined)
  const others = projects.filter((project) => !order.includes(project.id))

  return [...known, ...others].slice(0, RECENT_LIMIT)
}

function parseRecent(raw: unknown): string[] {
  if (!Array.isArray(raw)) {
    return []
  }

  return raw.filter((id): id is string => typeof id === 'string').slice(0, RECENT_LIMIT)
}
