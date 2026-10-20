import { useCallback, useContext, useEffect, useRef, useState, useSyncExternalStore } from 'react'

import { api } from './api'
import { kernelDisplay } from './data/kernel-display'
import { DataContext } from './data/hooks'
import type { DataStore } from './data/store'
import { matchedFrom } from './derive'
import { tr } from './i18n/i18n'
import { stripStatus } from './plan-session'
import type { ControlReference, Matched, Plan, Tab } from './types'

export const BASELINE = 'baseline'

const NO_CONTROL: ControlReference = { available: false, summary: '', brigades: 0, covered_orders: 0, late_starts: 0, rows: [] }

interface ComparedPlansInput {
  tab: Tab
  targetId: string | null
  dayId: string
  kernelDay: boolean
  plan: Plan | null
  onError: (message: string) => void
}

interface CacheEntry {
  version: number | null
  matched: Matched
}

export function useComparedPlans({ tab, targetId, dayId, kernelDay, onError }: ComparedPlansInput) {
  const store = useContext(DataContext)
  const [cache, setCache] = useState<Record<string, CacheEntry>>({})
  const requested = useRef(new Set<string>())
  const generation = useRef(0)
  const revision = useSyncExternalStore(store.subscribeRevision, store.revision, store.revision)
  const seenRevision = useRef(revision)
  const byId = Object.fromEntries(Object.entries(cache).map(([id, entry]) => [id, entry.matched]))

  useEffect(() => {
    if (seenRevision.current === revision) {
      return
    }
    seenRevision.current = revision
    generation.current += 1
    requested.current.clear()
    setCache({})
  }, [revision])

  const request = useCallback(
    (id: string) => {
      if (id === BASELINE || requested.current.has(id)) {
        return
      }
      requested.current.add(id)
      const at = generation.current

      loadMatched(store, id, dayId, kernelDay)
        .then(({ version, matched }) => {
          if (at !== generation.current) {
            return
          }
          setCache((current) => ({ ...current, [id]: { version, matched } }))
        })
        .catch((e) => {
          if (at !== generation.current) {
            return
          }
          requested.current.delete(id)
          onError(tr('ui.analysis.error.load', { reason: stripStatus((e as Error).message) }))
        })
    },
    [store, onError, dayId, kernelDay, revision],
  )

  useEffect(() => {
    if (tab === 'compare' && targetId) {
      request(targetId)
    }
  }, [tab, targetId, request])

  const clear = useCallback(() => {
    requested.current.clear()
    setCache({})
  }, [])

  return { byId, request, clear }
}

interface LoadedMatched {
  version: number | null
  matched: Matched
}

async function loadMatched(store: DataStore, id: string, dayId: string, kernelDay: boolean): Promise<LoadedMatched> {
  if (!kernelDay) {
    return { version: null, matched: matchedFrom(await api.getPlan(id)) }
  }

  const target = await loadDisplay(store, dayId, id)
  const baselineId = await baselineIdOf(store, dayId, target.display.plan.parent_plan_id, target.display.plan.id)
  const baseline = baselineId === null ? null : await loadPlan(store, dayId, baselineId)
  const matched: Matched = {
    optimized: target.display.plan,
    baseline,
    control: NO_CONTROL,
    scenario: target.display.scenario,
  }

  return { version: target.version, matched }
}

async function baselineIdOf(store: DataStore, dayId: string, parentId: string | null, currentId: string): Promise<string | null> {
  if (parentId !== null) {
    return parentId === currentId ? null : parentId
  }

  const tree = await store.load('kernel.tree', {})
  if (tree.state !== 'ready' || tree.data === null) {
    return null
  }
  const node = tree.data.folders.flatMap((folder) => folder.days).find((day) => day.day.id === dayId)
  const base = node?.plans.map((row) => row.plan).find((plan) => plan.parent_id === null)
  return base === undefined || base.id === currentId ? null : base.id
}

async function loadPlan(store: DataStore, dayId: string, planId: string): Promise<Plan | null> {
  try {
    return (await loadDisplay(store, dayId, planId)).display.plan
  } catch {
    return null
  }
}

async function loadDisplay(store: DataStore, dayId: string, planId: string) {
  const [view, paths] = await Promise.all([
    store.load('kernel.plan', { day_id: dayId, plan_id: planId }),
    store.load('kernel.paths', { day_id: dayId, plan_id: planId }),
  ])
  if (view.state !== 'ready' || view.data === null) {
    throw new Error(view.error === null ? tr('ui.data.failed') : tr(view.error))
  }
  const display = kernelDisplay(view.data, paths.data)
  if (display === null) {
    throw new Error(tr('ui.data.no-plan'))
  }

  return { display, version: view.data.plan?.version ?? null }
}
