import { useMemo } from 'react'

import { changedOrders, differingOrders, type EventRecord, type EventReview } from './derive'
import type { Plan } from './types'

interface PlanChangesInput {
  history: EventRecord[]
  review: EventReview | null
  hovered: Plan | null
  plan: Plan | null
}

export function usePlanChanges({ history, review, hovered, plan }: PlanChangesInput) {
  const last = history[history.length - 1] ?? null
  const changed = useMemo(() => changedOrders(last), [last])
  const reviewChanged = useMemo(() => changedOrders(review?.record ?? null), [review])
  const unavailable = useMemo(
    () => new Set(history.flatMap((h) => (h.event.type === 'engineer_unavailable' ? [h.event.engineer_id] : []))),
    [history],
  )
  const scheduleChanged = useMemo(() => {
    if (review) {
      return reviewChanged
    }
    return hovered && plan ? differingOrders(plan, hovered) : changed
  }, [review, reviewChanged, hovered, plan, changed])

  return { last, changed, reviewChanged, unavailable, scheduleChanged }
}
