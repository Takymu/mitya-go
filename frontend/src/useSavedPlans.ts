import { useCallback } from 'react'

import { api } from './api'
import { matchedFrom } from './derive'
import type { PlanResponse, SavedPlan } from './types'
import type { useMapInteraction } from './useMapInteraction'
import type { PlanState } from './usePlanState'
import type { useVariantPreviews } from './useVariantPreviews'

interface SavedPlansInput {
  state: PlanState
  accept: (response: PlanResponse) => void
  showPlan: (response: PlanResponse) => void
  map: ReturnType<typeof useMapInteraction>
  previews: ReturnType<typeof useVariantPreviews>
  setError: (message: string | null) => void
}

export function useSavedPlans({ state, accept, showPlan, map, previews, setError }: SavedPlansInput) {
  const { setInitial, variants, setMine, planRef, historyRef } = state
  const { setHoverVariant } = previews

  const copyPlan = useCallback(() => {
    const current = planRef.current
    if (!current) {
      return
    }
    const from = variants.find((v) => v.plan_id === current.id)?.title
    setMine({ planId: current.id, metrics: current.metrics, from, draft: true })
  }, [variants])

  const saveCurrent = useCallback(async (name: string) => {
    const current = planRef.current
    if (!current) {
      return
    }
    try {
      await api.savePlan(current.id, name)
    } catch (e) {
      setError(`План не сохранён: ${(e as Error).message}`)
      throw e
    }
  }, [])

  const openSaved = useCallback(
    async (item: SavedPlan) => {
      const current = planRef.current
      try {
        const response = await api.loadSaved(item.id, current?.id)
        const loaded = response.optimized
        if (!current) {
          accept(response)
        } else {
          if (!historyRef.current.length) {
            setInitial(matchedFrom(response))
          }
          showPlan(response)
        }
        setMine({ planId: loaded.id, title: item.name, metrics: loaded.metrics, from: item.from_title ?? undefined, draft: false })
        map.clearSelection()
        setHoverVariant(null)
      } catch (e) {
        setError(`План не открыт: ${(e as Error).message}`)
        throw e
      }
    },
    [accept, showPlan, map.clearSelection, setHoverVariant],
  )

  const removeSaved = useCallback(async (id: string) => {
    try {
      await api.deleteSaved(id)
    } catch (e) {
      setError(`План не удалён: ${(e as Error).message}`)
    }
  }, [])

  return { copyPlan, saveCurrent, openSaved, removeSaved }
}
