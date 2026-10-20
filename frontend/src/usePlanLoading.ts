import { useCallback, useEffect, useRef, type Dispatch, type SetStateAction } from 'react'

import { api, type PlanRequest } from './api'
import type { PlanParamsUi } from './components/PlanControl'
import { matchedFrom } from './derive'
import { isAbort, stripStatus } from './plan-session'
import type { PlanPreset } from './shell/editor-context'
import type { PlanResponse } from './types'
import type { useComparedPlans } from './useComparedPlans'
import type { useLiveRun } from './useLiveRun'
import type { useMapInteraction } from './useMapInteraction'
import type { PlanState } from './usePlanState'
import type { usePlanningRequests } from './usePlanningRequests'
import type { useScenarioCatalog } from './useScenarioCatalog'
import type { useVariantPreviews } from './useVariantPreviews'

interface PlanLoadingInput {
  state: PlanState
  enabled: boolean
  restoreCurrent: boolean
  catalog: ReturnType<typeof useScenarioCatalog>
  params: PlanParamsUi
  setParams: Dispatch<SetStateAction<PlanParamsUi>>
  required: Set<string>
  map: ReturnType<typeof useMapInteraction>
  previews: ReturnType<typeof useVariantPreviews>
  requests: ReturnType<typeof usePlanningRequests>
  live: ReturnType<typeof useLiveRun>
  compared: ReturnType<typeof useComparedPlans>
  resetRoads: () => void
  setError: (message: string | null) => void
}

export function usePlanLoading({
  state,
  enabled,
  restoreCurrent,
  catalog,
  params,
  setParams,
  required,
  map,
  previews,
  requests,
  live,
  compared,
  resetRoads,
  setError,
}: PlanLoadingInput) {
  const { setPreview, setInitial, plan, setPlan, scenario, setScenario, setUndoPlanId, setUndoAt, setEditNotice, operationalClock } = state
  const { setHistory, variants, setVariants, mine, setMine, setEventRecords, selectVariantRef, planRef, preEventRef } = state
  const { scenarioId } = catalog
  const { setHoverVariant, setVariantPlans } = previews
  const { cancelPlan, requestPlan } = requests

  const clearPlanState = useCallback(() => {
    setHistory([])
    setVariants([])
    setMine(null)
    setEventRecords({})
    compared.clear()
    preEventRef.current = null
  }, [compared.clear])

  useEffect(() => {
    cancelPlan()
    setPreview(null)
    setInitial(null)
    setPlan(null)
    setUndoPlanId(null)
    setEditNotice(null)
    setScenario(null)
    clearPlanState()
    setVariantPlans({})
    resetRoads()
    map.clearMap()
    setParams((p) => ({ ...p, engineerCount: null }))
    let cancelled = false
    if (enabled) {
      api
        .scenario(scenarioId)
        .then((s) => !cancelled && setPreview(s))
        .catch((e) => !cancelled && setError((e as Error).message))
    }
    return () => {
      cancelled = true
    }
  }, [enabled, scenarioId, catalog.scenarioVersion, cancelPlan, clearPlanState, setVariantPlans, resetRoads, map.clearMap])

  const showPlan = useCallback(
    (response: PlanResponse) => {
      planRef.current = response.optimized
      setPlan(response.optimized)
      setScenario(response.scenario)
      setParams((p) => ({ ...p, variableDuration: response.optimized.params.variable_duration ?? false, startMode: response.optimized.params.start_mode ?? 'existing' }))
      setUndoPlanId(response.undo_plan_id ?? null)
      setUndoAt(response.execution_time ?? null)
      setVariantPlans((cache) => ({ ...cache, [response.optimized.id]: response.optimized }))
    },
    [setVariantPlans],
  )

  const accept = useCallback(
    (response: PlanResponse) => {
      planRef.current = response.optimized
      setInitial(matchedFrom(response))
      setPlan(response.optimized)
      setScenario(response.scenario)
      setParams((p) => ({ ...p, variableDuration: response.optimized.params.variable_duration ?? false, startMode: response.optimized.params.start_mode ?? 'existing' }))
      setUndoPlanId(response.undo_plan_id ?? null)
      setUndoAt(response.execution_time ?? null)
      clearPlanState()
      setVariants(response.variants)
      setVariantPlans({ [response.optimized.id]: response.optimized })
      setHoverVariant(null)
    },
    [clearPlanState, setVariantPlans, setHoverVariant],
  )

  useEffect(() => {
    if (!enabled || !restoreCurrent) {
      return
    }
    let cancelled = false
    api.currentPlan(scenarioId).then((response) => {
      if (cancelled || !response || planRef.current) return
      accept(response)
      if (response.optimized.origin === 'manual') {
        setMine({ planId: response.optimized.id, metrics: response.optimized.metrics, draft: false })
      }
    }).catch(() => {})
    return () => { cancelled = true }
  }, [enabled, restoreCurrent, scenarioId, catalog.scenarioVersion, accept])

  const stoppedRef = useRef(false)
  useEffect(() => {
    let cancelled = false
    if (!plan) api.scenario(scenarioId, params.variableDuration, params.startMode).then((data) => !cancelled && setPreview(data)).catch(() => {})
    return () => { cancelled = true }
  }, [scenarioId, plan, params.variableDuration, params.startMode])
  const stopRun = useCallback(() => {
    stoppedRef.current = true
    cancelPlan()
  }, [cancelPlan])

  const run = useCallback(async (continueDay: boolean, preset?: PlanPreset) => {
    const used = preset?.params ?? params
    const request: PlanRequest = {
      scenarioId,
      objective: used.objective,
      timeLimit: used.timeLimit,
      lunch: used.lunch,
      engineerCount: used.engineerCount,
      allowReschedule: used.allowReschedule,
      variableDuration: used.variableDuration,
      startMode: used.startMode,
      variant: preset?.variant,
      resumePlanId: continueDay ? planRef.current?.id : undefined,
      atTime: continueDay ? operationalClock.current : null,
      requiredOrders: [...required].filter((id) => scenario?.orders.some((o) => o.id === id) ?? true),
    }
    setError(null)
    map.clearSelection()
    map.setCandidate(null)
    const before = { variants, mine }
    stoppedRef.current = false
    setVariants([])
    setMine(null)
    setHoverVariant(null)
    live.watchVariant(variants.find((v) => v.plan_id === plan?.id)?.key ?? null)
    try {
      const response = await requestPlan(request)
      if (!response) {
        return
      }
      accept(response)
      const watched = response.variants.find((v) => v.key === live.watchRef.current)
      if (watched && watched.plan_id !== response.optimized.id) {
        await selectVariantRef.current(watched.plan_id)
      }
    } catch (e) {
      if (isAbort(e)) {
        if (stoppedRef.current) {
          setVariants(before.variants)
          setMine(before.mine)
        }
        return
      }
      setError(`План не построен: ${stripStatus((e as Error).message)}`)
    }
  }, [scenarioId, params, required, scenario, requestPlan, accept, variants, mine, plan?.id, live.watchVariant, live.watchRef, map.clearSelection, map.setCandidate, setHoverVariant])

  return { showPlan, accept, stopRun, run }
}
