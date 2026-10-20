import { useCallback, useEffect, useMemo, useRef, useState } from 'react'

import type { EventRecord, EventReview } from './derive'
import { placedLabel } from './sim'
import type { Scenario, Variant } from './types'
import { planChanges, type PlanChanges } from './variant-diff'

declare module './derive' {
  interface EventReview {
    changesByPlan: Record<string, PlanChanges>
  }
}

export interface ReviewRequest {
  records: Record<string, EventRecord>
  variants: Variant[]
  recommended: string
  scenario: Scenario
}

interface PendingReview extends ReviewRequest {
  decide: (planId: string | null) => void
}

export function useEventReview() {
  const [pending, setPending] = useState<PendingReview | null>(null)
  const [choice, setChoice] = useState<string | null>(null)
  const [hover, setHover] = useState<string | null>(null)
  const [details, setDetails] = useState(false)

  const shownId = hover ?? choice ?? pending?.recommended ?? null
  const changesByPlan = useMemo(
    () => Object.fromEntries(Object.entries(pending?.records ?? {}).map(([id, record]) => [id, planChanges(record.before, record.after)])),
    [pending],
  )

  const review = useMemo<EventReview | null>(() => {
    const shown = pending && shownId ? pending.records[shownId] : null
    if (!pending || !shown) {
      return null
    }
    const chosen = choice ?? pending.recommended
    return {
      record: shown,
      scenario: pending.scenario,
      added: placedLabel(shown.event, shown.after, pending.scenario),
      decide: (apply) => pending.decide(apply ? chosen : null),
      variants: pending.variants,
      recommended: pending.recommended,
      chosen,
      dropsByPlan: Object.fromEntries(Object.entries(pending.records).map(([id, record]) => [id, record.diff.newly_unassigned])),
      changesByPlan,
      onChoose: (planId) => {
        setChoice(planId)
        setHover(null)
      },
      onPreview: setHover,
      previewed: hover,
    }
  }, [pending, shownId, choice, hover, changesByPlan])

  useEffect(() => {
    if (!review) {
      setDetails(false)
    }
  }, [review])

  const reviewRef = useRef<EventReview | null>(null)
  reviewRef.current = review

  const ask = useCallback((request: ReviewRequest) => {
    setChoice(quietestPlan(request.records, request.recommended))
    setHover(null)
    return new Promise<string | null>((decide) => setPending({ ...request, decide }))
  }, [])

  const close = useCallback(() => setPending(null), [])

  return { review, reviewRef, shownId, details, setDetails, ask, close }
}

export function quietestPlan(records: Record<string, EventRecord>, recommended: string): string {
  const best = records[recommended]
  if (!best) {
    return recommended
  }
  const covers = (record: EventRecord) => record.after.metrics.urgent_assigned === best.after.metrics.urgent_assigned && record.after.metrics.assigned === best.after.metrics.assigned
  const count = (id: string) => planChanges(records[id].before, records[id].after).count
  const candidates = Object.keys(records).filter((id) => covers(records[id]))
  return candidates.reduce((quietest, id) => (count(id) < count(quietest) ? id : quietest), recommended)
}
