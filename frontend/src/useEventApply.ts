import { useCallback, useContext } from 'react'

import { api, ApiError } from './api'
import { DataContext } from './data/hooks'
import { kernelDisplay, type KernelDisplay } from './data/kernel-display'
import { isLost, type DataStore } from './data/store'
import { POLL_MS } from './data/useCompute'
import { kernelEvent, kernelEventRecord } from './day/kernel-events'
import { addedLabel } from './derive'
import { tr } from './i18n/i18n'
import { KernelError } from './kernel/client'
import type { Committed, Operation, PlanView } from './kernel/types'
import { collectEventRecords, planEventMessage } from './plan-session'
import { minutes } from './time'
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
  kernel?: {
    dayId: string | null
    view: PlanView | null
    display: KernelDisplay | null
    onAccepted: (planId: string) => void
  }
}

export function useEventApply({ state, previews, requests, eventReview, setError, kernel }: EventApplyInput) {
  const store = useContext(DataContext)
  const { setPlan, setScenario, setUndoPlanId, setHistory, variants, setVariants, mine, setMine, setEventRecords, planRef, historyRef, preEventRef } = state
  const { setHoverVariant, setVariantPlans } = previews
  const { requestEvent } = requests

  const applyEvent = useCallback(
    async (event: PlanEvent) => {
      if (kernel?.dayId !== null && kernel?.dayId !== undefined && kernel.view?.plan && kernel.display) {
        return applyKernelEvent(event, kernel.dayId, kernel.view, kernel.display, store, eventReview, setError, kernel.onAccepted)
      }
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
    [requestEvent, eventReview.ask, eventReview.close, variants, mine, setHoverVariant, setVariantPlans, kernel, store, setError],
  )

  return applyEvent
}

async function applyKernelEvent(
  event: PlanEvent,
  dayId: string,
  view: PlanView,
  display: KernelDisplay,
  store: DataStore,
  eventReview: ReturnType<typeof useEventReview>,
  setError: (message: string | null) => void,
  onAccepted: (planId: string) => void,
) {
  const started = Date.now()
  const base = view.plan!
  try {
    const at = minutes(event.time)
    const eventInput = event.type === 'new_order'
      ? `ui.new.${event.order.id}`
      : kernelEvent(event)
    if (event.type === 'new_order') {
      await store.transport.command({ name: 'data-beeline.add-order', day_id: dayId, args: { event_id: eventInput, at, order: event.order } })
    }
    let operation = await store.transport.startOperation('kernel.compute', {
      day_id: dayId,
      plan_id: base.id,
      expected_version: base.version,
      at,
      args: {
        plugins: base.params.plugins,
        settings: base.params.settings,
        events: [eventInput],
        variants: [
          { settings: {} },
          {
            plugins: base.params.plugins.includes('stability') ? base.params.plugins : [...base.params.plugins, 'stability'],
            settings: { stability: { price_m: 300000, quiet_price_m: 300000 } },
          },
        ],
      },
    })
    while (operation.state === 'running') {
      await new Promise((resolve) => window.setTimeout(resolve, POLL_MS))
      try {
        operation = await store.transport.operation(operation.id)
      } catch (error) {
        if (!isLost(error)) {
          throw error
        }
      }
    }
    const result = completed(operation)
    const planIds = Array.isArray(result.result.plans) ? result.result.plans.filter((id): id is string => typeof id === 'string') : []
    const ids = planIds.length > 0 ? planIds : result.plan_id ? [result.plan_id] : []
    if (ids.length === 0 || result.plan_id === null) {
      throw new Error(tr('ui.day.kernel.no-variants'))
    }
    store.invalidate()
    const loaded = await Promise.all(ids.map((id) => store.load('kernel.plan', { day_id: dayId, plan_id: id })))
    const plans = loaded.map((item) => item.data && kernelDisplay(item.data, null))
    if (plans.some((plan) => plan === null) || loaded.some((item) => item.data?.plan === null)) {
      throw new Error(tr('ui.day.kernel.variants-unavailable'))
    }
    const records = Object.fromEntries(ids.map((id, index) => [id, kernelEventRecord(event, display.plan, plans[index]!.plan)]))
    const scenario = plans[ids.indexOf(result.plan_id)]!.scenario
    const variants = ids.map((id, index) => ({
      name: 'kernel',
      key: 'balanced' as const,
      title: tr(index === 0 ? 'ui.day.decision.variant-current' : 'ui.day.decision.variant-stable'),
      plan_id: id,
      metrics: plans[index]!.plan.metrics,
    }))
    const chosenId = await eventReview.ask({ records, variants, recommended: result.plan_id, scenario })
    if (!chosenId) {
      eventReview.close()
      return { moved: 0, frozen: 0, planId: base.id, seconds: Math.round((Date.now() - started) / 1000), rejected: true }
    }
    const chosen = loaded[ids.indexOf(chosenId)].data!.plan!
    await store.transport.command({ name: 'kernel.select', day_id: dayId, plan_id: chosenId, expected_version: chosen.version })
    store.invalidate()
    eventReview.close()
    onAccepted(chosenId)
    const record = records[chosenId]
    return {
      moved: record.changes.changed.length,
      frozen: record.changes.frozen.length,
      planId: chosenId,
      seconds: Math.round((Date.now() - started) / 1000),
      added: addedLabel(event, record.after, scenario),
    }
  } catch (error) {
    eventReview.close()
    const message = error instanceof KernelError && error.reasons[0] ? tr(error.reasons[0]) : error instanceof Error ? error.message : String(error)
    setError(tr('ui.day.alert.failed', { reason: message }))
    throw new ApiError(message, 0)
  }
}

function completed(operation: Operation): Committed {
  if (operation.state !== 'done' || operation.result === null) {
    throw new Error(operation.message ? tr(operation.message) : tr('ui.day.kernel.compute-incomplete'))
  }
  return JSON.parse(operation.result) as Committed
}
