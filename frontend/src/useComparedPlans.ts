import { useCallback, useEffect, useRef, useState } from 'react'

import { api } from './api'
import { matchedFrom } from './derive'
import { tr } from './i18n/i18n'
import { stripStatus } from './plan-session'
import type { Matched, Plan, Tab } from './types'

export const BASELINE = 'baseline'

interface ComparedPlansInput {
  tab: Tab
  targetId: string | null
  plan: Plan | null
  onError: (message: string) => void
}

export function useComparedPlans({ tab, targetId, onError }: ComparedPlansInput) {
  const [byId, setById] = useState<Record<string, Matched>>({})
  const requested = useRef(new Set<string>())

  const request = useCallback(
    (id: string) => {
      if (id === BASELINE || requested.current.has(id)) {
        return
      }
      requested.current.add(id)

      api
        .getPlan(id)
        .then((response) => setById((cache) => ({ ...cache, [id]: matchedFrom(response) })))
        .catch((e) => {
          requested.current.delete(id)
          onError(tr('ui.analysis.error.load', { reason: stripStatus((e as Error).message) }))
        })
    },
    [onError],
  )

  useEffect(() => {
    if (tab === 'compare' && targetId) {
      request(targetId)
    }
  }, [tab, targetId, request])

  const clear = useCallback(() => {
    requested.current.clear()
    setById({})
  }, [])

  return { byId, request, clear }
}
