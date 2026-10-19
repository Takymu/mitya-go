import { useCallback } from 'react'

import { api, ApiError } from './api'
import { addedLabel } from './derive'
import { collectEventRecords, planEventMessage } from './plan-session'
import type { PlanEvent } from './types'
import type { useEventReview } from './useEventReview'
import type { PlanState } from './usePlanState'
import type { usePlanningRequests } from './usePlanningRequests'
import type { useVariantPreviews } from './useVariantPreviews'

interface EventApplyInput {
  state: PlanState
  previews: ReturnType<typeof useVariantPreviews>
  requests: ReturnType<typeof usePlanningRequests>
  eventReview: ReturnType<typeof useEventReview>
  setError: (message: string | null) => void
}

export function useEventApply({ state, previews, requests, eventReview, setError }: EventApplyInput) {
  const { setPlan, setScenario, setUndoPlanId, setHistory, variants, setVariants, mine, setMine, setEventRecords, planRef, historyRef, preEventRef } = state
  const { setHoverVariant, setVariantPlans } = previews
  const { requestEvent } = requests

  const applyEvent = useCallback(
    async (event: PlanEvent) => {
      const before = planRef.current
      if (!before) {
        throw new ApiError('Плана нет.', 0)
      }
      const started = Date.now()
      let response
      try {
        response = await requestEvent(before, event)
      } catch (e) {
        const message = planEventMessage(e)
        setError(`Событие не применено: ${message}`)
        throw new ApiError(message, 0)
      }
      const recommended = response.plan.id
      const records = await collectEventRecords(event, before, response)
      const eventVariants = response.variants.filter((v) => records[v.plan_id])
      const scenarioAfter = response.scenario
      const chosenId = await eventReview.ask({ records, variants: eventVariants, recommended, scenario: scenarioAfter })
      eventReview.close()
      setHoverVariant(null)
      const record = records[chosenId ?? recommended]
      const summary = {
        moved: record.changes.changed.length,
        frozen: record.changes.frozen.length,
        planId: record.after.id,
        seconds: Math.round((Date.now() - started) / 1000),
        added: addedLabel(event, record.after, scenarioAfter),
      }
      if (!chosenId) {
        return { ...summary, planId: before.id, rejected: true }
      }
      await api.select(chosenId)
      setUndoPlanId(null)
      if (!historyRef.current.length) {
        preEventRef.current = { variants, mine }
      }
      setHistory((items) => [...items, record])
      setPlan(record.after)
      setScenario(scenarioAfter)
      setVariants(eventVariants)
      setMine(null)
      setEventRecords((all) => ({ ...all, ...records }))
      setVariantPlans((cache) => ({ ...cache, ...Object.fromEntries(Object.values(records).map((r) => [r.after.id, r.after])) }))
      return summary
    },
    [requestEvent, eventReview.ask, eventReview.close, variants, mine, setHoverVariant, setVariantPlans],
  )

  return applyEvent
}
