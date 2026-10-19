import { useCallback, useEffect, useRef, useState } from 'react'

import { api, ApiError, operationId } from './api'
import type { AssignResult } from './components/JobPanel'
import { matchedFrom, type EventReview } from './derive'
import { tr } from './i18n/i18n'
import { km } from './labels'
import { describeAssignment } from './plan-session'
import type { PlanResponse, RunningJob } from './types'
import type { useMapInteraction } from './useMapInteraction'
import type { PlanState } from './usePlanState'
import type { useVariantPreviews } from './useVariantPreviews'

interface PlanEditsInput {
  state: PlanState
  showPlan: (response: PlanResponse) => void
  map: ReturnType<typeof useMapInteraction>
  previews: ReturnType<typeof useVariantPreviews>
  job: RunningJob | null
  review: EventReview | null
  setError: (message: string | null) => void
}

export function usePlanEdits({ state, showPlan, map, previews, job, review, setError }: PlanEditsInput) {
  const { setInitial, setPlan, scenario, setScenario, undoPlanId, setUndoPlanId, undoAt, setUndoAt, setEditNotice } = state
  const { operationalClock, pauseSimulation, variants, setMine, setEventRecords, planRef, historyRef } = state
  const { setVariantPlans } = previews
  const [editing, setEditing] = useState(false)
  const editPending = useRef(false)

  const assign = useCallback(
    async (orderId: string, engineerId: string | null, position: number | 'best'): Promise<AssignResult> => {
      const current = planRef.current
      if (!current || !scenario) {
        return { ok: false, text: 'Плана нет.' }
      }
      if (editPending.current) return { ok: false, text: 'Дождитесь завершения предыдущего изменения.' }
      pauseSimulation.current()
      editPending.current = true
      setEditing(true)
      const before = current.metrics
      try {
        const response = await api.manual(current.id, orderId, engineerId, position, operationalClock.current)
        const after = response.optimized
        if (after.id === current.id) return { ok: true, text: 'Маршрут не изменился.' }
        if (planRef.current?.id !== current.id) return { ok: false, text: 'Открыт другой план. Результат переноса сохранён в прежней ветке.' }
        setPlan(after)
        setUndoPlanId(response.undo_plan_id ?? null)
        setUndoAt(response.execution_time ?? null)
        setEditNotice(null)
        setScenario(response.scenario)
        setVariantPlans((cache) => ({ ...cache, [after.id]: after }))
        const from = variants.find((v) => v.plan_id === current.id)?.title
        setMine((m) => ({ planId: after.id, metrics: after.metrics, from: m?.planId === current.id ? m.from : from, draft: false }))
        setEventRecords((records) => (records[current.id] ? { ...records, [after.id]: records[current.id] } : records))
        if (!historyRef.current.length) {
          setInitial(matchedFrom(response))
        }
        const where = describeAssignment(orderId, engineerId, after, scenario.engineers)
        return {
          ok: true,
          text: `${where} Пробег ${km(before.distance_total_km)} → ${km(after.metrics.distance_total_km)} км.`,
        }
      } catch (e) {
        const message = (e as Error).message
        return { ok: false, text: e instanceof ApiError && e.status === 422 ? message : `Ошибка сервиса: ${message}` }
      } finally {
        editPending.current = false
        setEditing(false)
      }
    },
    [scenario, variants, setVariantPlans],
  )

  const undo = useCallback(async () => {
    const current = planRef.current
    if (!current || editPending.current) return
    if (!undoPlanId) {
      setEditNotice(tr('ui.shell.undo.nothing'))
      return
    }
    if (operationalClock.current !== undoAt) {
      setEditNotice(tr('ui.shell.undo.clock', { time: undoAt ?? '' }))
      return
    }
    pauseSimulation.current()
    editPending.current = true
    setEditing(true)
    try {
      const response = await api.select(undoPlanId, {
        from_plan_id: current.id, undo: true, operation_id: operationId(), at_time: operationalClock.current,
      })
      if (planRef.current?.id !== current.id) return
      showPlan(response)
      const restored = response.optimized
      setMine((previous) => restored.origin === 'manual' ? {
        planId: restored.id, metrics: restored.metrics, from: previous?.from, draft: false,
      } : null)
      if (!historyRef.current.length) setInitial(matchedFrom(response))
      map.setCandidate(null)
      setEditNotice('Последний ручной перенос отменён. Маршруты и показатели восстановлены.')
    } catch (e) {
      setError((e as Error).message)
    } finally {
      editPending.current = false
      setEditing(false)
    }
  }, [undoPlanId, undoAt, showPlan, map.setCandidate])

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const node = event.target as HTMLElement | null
      if (node?.isContentEditable || node?.closest('input, textarea, select, [contenteditable], [role="textbox"]')) return
      if ((event.ctrlKey || event.metaKey) && (event.code === 'KeyZ' || event.key.toLowerCase() === 'z') && !event.shiftKey && !job && !review) {
        event.preventDefault()
        void undo()
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [undo, undoPlanId, job, review])

  const changeSettings = useCallback(async (work: () => Promise<PlanResponse>, notice = 'Параметры применены, маршруты пересчитаны.') => {
    if (editPending.current) return
    pauseSimulation.current()
    editPending.current = true
    setEditing(true)
    const branch = planRef.current?.id
    try {
      const response = await work()
      if (planRef.current?.id !== branch) {
        setEditNotice(tr('ui.shell.edit.stale'))
        return
      }
      const same = response.optimized.id === branch
      showPlan(response)
      if (!same) setMine({ planId: response.optimized.id, metrics: response.optimized.metrics, draft: false })
      if (!historyRef.current.length) setInitial(matchedFrom(response))
      map.setCandidate(null)
      setEditNotice(notice)
    } finally { editPending.current = false; setEditing(false) }
  }, [showPlan, map.setCandidate])

  return { editing, assign, undo, changeSettings }
}
