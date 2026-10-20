import { useContext, useEffect, useMemo, useState } from 'react'

import { DataContext, useDayView, useFieldView } from '../data/hooks'
import { queryKey, type DataStore, type QueryName } from '../data/store'
import { query } from '../kernel/client'
import type { DayView, FieldView, Message } from '../kernel/types'
import { PRESENCE_QUERY, type Presence } from '../plugins/engineer-link/presence'
import { useEditor } from '../shell/editor-context'
import { useDayMode } from './day-mode'
import { useCursorStates, type CursorStates } from '../map/useCursorStates'

export const REAL_POLL_MS = 10_000
const PRESENCE_POLL_MS = 15_000

export interface RealDay {
  active: boolean
  state: 'off' | 'loading' | 'ready' | 'error'
  day: DayView | null
  field: FieldView | null
  error: Message | null
  planned?: CursorStates['engineers']
}

interface Poll {
  store: DataStore
  name: QueryName
  args: Record<string, unknown>
  count: number
  timer: number
}

const polls = new Map<string, Poll>()

export function useRealDay(): RealDay {
  const { kernelDayId, kernel, workspace } = useEditor()
  const mode = useDayMode(kernel)
  const store = useContext(DataContext)
  const active = workspace === 'day' && mode === 'execution' && kernelDayId !== null
  const dayArgs = useMemo(() => ({ day_id: kernelDayId, at_s: null }), [kernelDayId])
  const fieldArgs = useMemo(() => ({ day_id: kernelDayId }), [kernelDayId])
  const dayView = useDayView(active ? kernelDayId : null, null)
  const fieldView = useFieldView(active ? kernelDayId : null)
  const cursor = useCursorStates(active && dayView.data !== null ? dayView.data.at_s / 60 : null, dayView.data?.plan?.id ?? null)
  usePoll(store, 'kernel.day', dayArgs, active)
  usePoll(store, 'kernel.field', fieldArgs, active)

  if (!active) {
    return { active, state: 'off', day: null, field: null, error: null }
  }
  const off = dayView.state === 'off' || fieldView.state === 'off' ? { key: 'ui.day.field.unavailable', params: {} } : null
  const error = dayView.error ?? fieldView.error ?? off
  const ready = dayView.state === 'ready' && fieldView.state === 'ready'
  const state = ready ? 'ready' : error === null ? 'loading' : 'error'

  return { active, state, day: dayView.data, field: fieldView.data, error, planned: cursor?.engineers }
}

function usePoll(store: DataStore, name: QueryName, args: Record<string, unknown>, active: boolean): void {
  const key = queryKey(name, args)

  useEffect(() => {
    if (!active) {
      return
    }
    let poll = polls.get(key)
    if (poll === undefined) {
      poll = { store, name, args, count: 0, timer: 0 }
      poll.timer = window.setInterval(() => poll?.store.refresh(poll.name, poll.args as never), REAL_POLL_MS)
      polls.set(key, poll)
    }
    poll.count += 1
    return () => {
      const found = polls.get(key)
      if (found === undefined) {
        return
      }
      found.count -= 1
      if (found.count === 0) {
        window.clearInterval(found.timer)
        polls.delete(key)
      }
    }
  }, [active, key, store, name, args])
}

export function useFieldPresence(active: boolean, dayId: string): Presence[] | null {
  const [items, setItems] = useState<Presence[] | null>(null)

  useEffect(() => {
    if (!active) {
      setItems(null)
      return
    }
    let current = true
    const load = () => {
      query<Presence[]>(PRESENCE_QUERY, { day_id: dayId })
        .then((next) => {
          if (current) {
            setItems(next)
          }
        })
        .catch(() => {
          if (current) {
            setItems(null)
          }
        })
    }
    load()
    const timer = window.setInterval(load, PRESENCE_POLL_MS)
    return () => {
      current = false
      window.clearInterval(timer)
    }
  }, [active, dayId])

  return active ? items : null
}
