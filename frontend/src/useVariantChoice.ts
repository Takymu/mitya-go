import { useCallback, useState } from 'react'

import { api } from './api'
import { matchedFrom } from './derive'
import type { PlanResponse } from './types'
import type { useMapInteraction } from './useMapInteraction'
import type { PlanState } from './usePlanState'
import type { useVariantPreviews } from './useVariantPreviews'

interface VariantChoiceInput {
  state: PlanState
  showPlan: (response: PlanResponse) => void
  map: ReturnType<typeof useMapInteraction>
  previews: ReturnType<typeof useVariantPreviews>
  simTouched: boolean
  setError: (message: string | null) => void
}

export function useVariantChoice({ state, showPlan, map, previews, simTouched, setError }: VariantChoiceInput) {
  const { setInitial, plan, setHistory, setMine, eventRecords, selectVariantRef, historyRef } = state
  const { setHoverVariant } = previews
  const [selecting, setSelecting] = useState<string | null>(null)
  const [pendingSwitch, setPendingSwitch] = useState<string | null>(null)

  const selectVariant = useCallback(
    async (planId: string) => {
      if (planId === plan?.id) {
        setMine((m) => (m?.draft ? null : m))
        return
      }
      setSelecting(planId)
      try {
        const response = await api.select(planId)
        const record = eventRecords[planId]
        if (!historyRef.current.length) {
          setInitial(matchedFrom(response))
          setHistory([])
        } else if (record) {
          setHistory((items) => [...items.slice(0, -1), record])
        }
        showPlan(response)
        setMine((m) => (m?.draft ? null : m))
        map.clearSelection()
      } catch (e) {
        setError(`Вариант не выбран: ${(e as Error).message}`)
      } finally {
        setSelecting(null)
        setHoverVariant(null)
      }
    },
    [plan?.id, eventRecords, showPlan, map.clearSelection, setHoverVariant],
  )
  selectVariantRef.current = selectVariant

  const requestVariant = useCallback(
    (planId: string) => {
      if (planId === plan?.id || !simTouched || historyRef.current.length) {
        void selectVariant(planId)
        return
      }
      setPendingSwitch(planId)
    },
    [plan?.id, simTouched, selectVariant],
  )

  const confirmSwitch = () => {
    if (!pendingSwitch) {
      return
    }
    setPendingSwitch(null)
    void selectVariant(pendingSwitch)
  }

  return { selecting, pendingSwitch, setPendingSwitch, requestVariant, confirmSwitch }
}
