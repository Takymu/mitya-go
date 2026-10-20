import { useCallback, useContext, useEffect, useState } from 'react'

import { DataContext, useDayView } from '../data/hooks'
import type { DriftView } from '../kernel/types'
import { useEditor } from '../shell/editor-context'
import { selectDriftPlan } from './kernel-commands'

export interface DayDrift {
  drift: DriftView | null
  open: boolean
  show: () => void
  dismiss: () => void
  accept: () => Promise<boolean>
}

export function useDayDrift(dayId: string | null, active = true): DayDrift {
  const store = useContext(DataContext)
  const { actions } = useEditor()
  const view = useDayView(dayId, null)
  const found = view.data?.drift ?? null
  const [hidden, setHidden] = useState<string | null>(null)
  const [opened, setOpened] = useState<string | null>(null)
  const drift = found !== null && hidden !== found.plan.id ? found : null
  const open = drift !== null && opened === drift.plan.id

  useEffect(() => {
    if (dayId === null || !active) {
      return
    }
    const timer = window.setInterval(() => store.invalidate(), 10_000)
    return () => window.clearInterval(timer)
  }, [active, dayId, store])

  const show = useCallback(() => {
    if (drift !== null) {
      setOpened(drift.plan.id)
    }
  }, [drift])

  const dismiss = useCallback(() => {
    if (drift !== null) {
      setHidden(drift.plan.id)
      setOpened(null)
    }
  }, [drift])

  const accept = useCallback(async () => {
    if (dayId === null || drift === null) {
      return false
    }
    try {
      await selectDriftPlan(store.transport, dayId, drift.plan)
      await actions.openPlan(drift.plan.id)
      setHidden(drift.plan.id)
      setOpened(null)
      store.invalidate()
      return true
    } catch {
      return false
    }
  }, [actions, dayId, drift, store])

  return { drift, open, show, dismiss, accept }
}
