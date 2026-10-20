import { createContext, useCallback, useContext, useSyncExternalStore } from 'react'
import type { CardArgs, CardView, CompareView, DayView, FieldView, PathsView, PlanTree, PlanView, SettingsView } from '../kernel/types'
import { useUrlState } from '../state/useUrlState'
import { useLastCompute } from './last-compute'
import { createDataStore, queryKey, type DataStore, type Loaded, type QueryArgs, type QueryName, type QueryResult } from './store'
import { usePathBatches, type PathPriority } from './path-batches'

export const DataContext = createContext<DataStore>(createDataStore())

export type PluginQueryName = `${string}.${string}`

const NO_DAY: Loaded<never> = { state: 'error', data: null, error: { key: 'ui.data.no-day', params: {} } }
const NO_PLAN: Loaded<never> = { state: 'error', data: null, error: { key: 'ui.data.no-plan', params: {} } }
const NO_ARGS = {}

export function usePlanView(planId: string | null): Loaded<PlanView> {
  const [{ day }] = useUrlState()
  return useQuery('kernel.plan', day === null ? NO_DAY : { day_id: day, plan_id: planId })
}

export function useKernelPlan(dayId: string | null, planId: string | null): Loaded<PlanView> {
  const preview = useOperationPreview(dayId, planId)
  return useQuery('kernel.plan', preview ? NO_PLAN : dayId === null ? NO_DAY : { day_id: dayId, plan_id: planId })
}

export function useDayView(dayId: string | null, atSecond: number | null): Loaded<DayView> {
  return useQuery('kernel.day', dayId === null ? NO_DAY : { day_id: dayId, at_s: atSecond })
}

export function useFieldView(dayId: string | null): Loaded<FieldView> {
  return useQuery('kernel.field', dayId === null ? NO_DAY : { day_id: dayId })
}

export function usePlanTree(): Loaded<PlanTree> {
  return useQuery('kernel.tree', NO_ARGS)
}

export function useCompare(a: string | null, b: string | null): Loaded<CompareView> {
  return useQuery('kernel.compare', a === null || b === null ? NO_PLAN : { a, b })
}

export function usePaths(planId: string | null, priority?: PathPriority): Loaded<PathsView> {
  const [{ day }] = useUrlState()
  return useKernelPaths(day, planId, priority)
}

export function useKernelPaths(dayId: string | null, planId: string | null, priority?: PathPriority): Loaded<PathsView> {
  const store = useContext(DataContext)
  const plan = useKernelPlan(dayId, planId)
  return usePathBatches(store, dayId, plan, priority)
}

export function useCard(target: Omit<CardArgs, 'day_id'>): Loaded<CardView> {
  const [{ day, plan }] = useUrlState()
  const args = day === null ? NO_DAY : {
    day_id: day,
    plan_id: target.plan_id === undefined ? plan : target.plan_id,
    order_id: target.order_id ?? null,
    engineer_id: target.engineer_id ?? null,
  }
  return useQuery('kernel.card', args)
}

export function useSettingsView(): Loaded<SettingsView> {
  return useQuery('kernel.settings', NO_ARGS)
}

export function usePluginQuery<T>(name: PluginQueryName, args: Record<string, unknown> | null): Loaded<T> {
  const query = name as QueryName
  const answer = useQuery(query, args === null ? NO_PLAN : (args as QueryArgs<typeof query>))
  return answer as unknown as Loaded<T>
}

function useOperationPreview(dayId: string | null, planId: string | null): boolean {
  const compute = useLastCompute()
  return compute?.dayId === dayId && (compute.variants?.previews.some((preview) => preview.plan.id === planId) ?? false)
}

function useQuery<N extends QueryName>(name: N, args: QueryArgs<N> | Loaded<never>): Loaded<QueryResult<N>> {
  const store = useContext(DataContext)
  const missing = isLoaded(args) ? args : null
  const key = missing === null ? queryKey(name, args) : null
  const subscribe = useCallback(
    (listener: () => void) => (key === null ? () => undefined : store.subscribe(key, listener)),
    [store, key],
  )
  const snapshot = () => missing ?? store.read(name, args as QueryArgs<N>)
  return useSyncExternalStore(subscribe, snapshot, snapshot)
}

function isLoaded(value: object): value is Loaded<never> {
  return 'state' in value
}
