import { DATE_GROUPS, PLAN_STATUSES, type DateGroup, type PlanStatus } from './project-tree'
import { isRecord, storedValue } from './stored-value'

export interface TreeFilter {
  zone: string | null
  period: DateGroup | null
  status: PlanStatus | null
}

export interface TreeSettings {
  visiblePlans: number
  grouped: boolean
  collapsed: DateGroup[]
  filter: TreeFilter
}

export const TREE_SETTINGS_KEY = 'tree-settings'
export const VISIBLE_PLANS_LIMITS = { min: 1, max: 20 }

export const NO_FILTER: TreeFilter = { zone: null, period: null, status: null }

export const DEFAULT_TREE_SETTINGS: TreeSettings = {
  visiblePlans: 5,
  grouped: true,
  collapsed: ['earlier'],
  filter: NO_FILTER,
}

export function isFiltered(filter: TreeFilter): boolean {
  return filter.zone !== null || filter.period !== null || filter.status !== null
}

const settings = storedValue(TREE_SETTINGS_KEY, parseTreeSettings)

export function useTreeSettings(): [TreeSettings, (patch: Partial<TreeSettings>) => void] {
  return [settings.use(), updateTreeSettings]
}

export function updateTreeSettings(patch: Partial<TreeSettings>): void {
  settings.write({ ...settings.read(), ...patch })
}

export function parseTreeSettings(raw: unknown): TreeSettings {
  if (!isRecord(raw)) {
    return DEFAULT_TREE_SETTINGS
  }

  return {
    visiblePlans: parseVisiblePlans(raw.visiblePlans),
    grouped: typeof raw.grouped === 'boolean' ? raw.grouped : DEFAULT_TREE_SETTINGS.grouped,
    collapsed: Array.isArray(raw.collapsed) ? raw.collapsed.filter(isDateGroup) : DEFAULT_TREE_SETTINGS.collapsed,
    filter: parseFilter(raw.filter),
  }
}

function parseVisiblePlans(value: unknown): number {
  if (typeof value !== 'number' || !Number.isInteger(value)) {
    return DEFAULT_TREE_SETTINGS.visiblePlans
  }

  return Math.min(VISIBLE_PLANS_LIMITS.max, Math.max(VISIBLE_PLANS_LIMITS.min, value))
}

function parseFilter(raw: unknown): TreeFilter {
  if (!isRecord(raw)) {
    return NO_FILTER
  }

  return {
    zone: typeof raw.zone === 'string' ? raw.zone : null,
    period: isDateGroup(raw.period) ? raw.period : null,
    status: PLAN_STATUSES.find((status) => status === raw.status) ?? null,
  }
}

function isDateGroup(value: unknown): value is DateGroup {
  return DATE_GROUPS.some((group) => group === value)
}
