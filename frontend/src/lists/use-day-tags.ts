import { useCallback, useContext, useEffect, useMemo, useRef, useState } from 'react'

import { DataContext } from '../data/hooks'
import { command, KernelError, query } from '../kernel/client'
import type { Message } from '../kernel/types'
import type { Kernel } from '../kernel/useKernel'
import { EMPTY_TAG_INDEX, tagIndex, type DayTag, type TagIndex } from './tags-filter'

export const TAGS_PLUGIN = 'tags'
export const TAGS_QUERY = 'tags.list'
const DAY_QUERY = 'kernel.day'

export interface DayTags {
  enabled: boolean
  lastEditSeq: number | null
  groups: DayTag[]
  index: TagIndex
  pending: boolean
  error: Message | null
  add: (kind: 'order' | 'engineer', id: string, tag: string) => Promise<boolean>
  remove: (kind: 'order' | 'engineer', id: string, tag: string) => Promise<boolean>
  undo: () => Promise<boolean>
  reload: () => void
}

export const NO_DAY_TAGS: DayTags = {
  enabled: false,
  lastEditSeq: null,
  groups: [],
  index: EMPTY_TAG_INDEX,
  pending: false,
  error: null,
  add: async () => false,
  remove: async () => false,
  undo: async () => false,
  reload: () => undefined,
}

export function tagsEnabled(kernel: Kernel): boolean {
  return kernel.state === 'on' && kernel.plugins.some((status) => status.enabled && status.manifest.id === TAGS_PLUGIN)
}

export function useDayTags(dayId: string | null, kernel: Kernel): DayTags {
  const store = useContext(DataContext)
  const candidate = tagsEnabled(kernel)
  const [supported, setSupported] = useState(false)
  const [groups, setGroups] = useState<DayTag[]>([])
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<Message | null>(null)
  const [edits, setEdits] = useState<number[]>([])
  const alive = useRef(true)
  const active = useRef({ day: dayId, candidate })
  const verified = useRef<string | null>(null)
  const generations = useRef(new Map<string, number>())

  useEffect(() => {
    alive.current = true
    return () => {
      alive.current = false
    }
  }, [])

  useEffect(() => {
    active.current = { day: dayId, candidate }
    verified.current = null
    setSupported(false)
    setPending(false)
    setError(null)
    setEdits([])
  }, [candidate, dayId])

  const load = useCallback(async () => {
    if (!candidate || dayId === null) {
      setGroups([])
      return
    }
    const day = dayId
    if (active.current.day !== day) {
      return
    }
    const generation = (generations.current.get(day) ?? 0) + 1
    generations.current.set(day, generation)
    const live = () => alive.current && active.current.candidate && active.current.day === day && generations.current.get(day) === generation

    try {
      if (verified.current !== day) {
        await query(DAY_QUERY, { day_id: day, at_s: null })
        if (!live()) {
          return
        }
        verified.current = day
        setSupported(true)
      }
      const answer = await query<DayTag[]>(TAGS_QUERY, { day_id: day })
      if (!live()) {
        return
      }
      setGroups(Array.isArray(answer) ? answer : [])
      setError(null)
    } catch (failure) {
      if (!live()) {
        return
      }
      if (isMissingDay(failure)) {
        verified.current = null
        setSupported(false)
        setGroups([])
        return
      }
      setGroups([])
      setError(reasonOf(failure))
    }
  }, [candidate, dayId])

  useEffect(() => {
    void load()
  }, [load])

  const run = useCallback(
    async (name: string, args: Record<string, unknown>): Promise<boolean> => {
      if (!candidate || dayId === null) {
        return false
      }
      const day = dayId
      setPending(true)
      setError(null)
      try {
        const committed = await command({ name, args, day_id: day })
        if (active.current.day === day) {
          setEdits((current) => name === 'kernel.undo' ? current.slice(0, -1) : [...current, committed.seq])
          store.invalidate()
          await load()
        }
        return true
      } catch (failure) {
        if (active.current.day === day) {
          setError(reasonOf(failure))
        }
        return false
      } finally {
        if (active.current.day === day) {
          setPending(false)
        }
      }
    },
    [candidate, dayId, load, store],
  )

  const add = useCallback((kind: 'order' | 'engineer', id: string, tag: string) => run('tags.add', { target_kind: kind, target_id: id, tag }), [run])
  const remove = useCallback((kind: 'order' | 'engineer', id: string, tag: string) => run('tags.remove', { target_kind: kind, target_id: id, tag }), [run])
  const undo = useCallback(() => run('kernel.undo', {}), [run])
  const reload = useCallback(() => void load(), [load])
  const index = useMemo(() => tagIndex(groups), [groups])
  const enabled = candidate && supported && dayId !== null && active.current.day === dayId

  return { enabled, lastEditSeq: edits.at(-1) ?? null, groups, index, pending, error, add, remove, undo, reload }
}

function isMissingDay(failure: unknown): boolean {
  return failure instanceof KernelError && failure.reasons[0]?.key === 'kernel.day.missing'
}

function reasonOf(failure: unknown): Message {
  return failure instanceof KernelError && failure.reasons[0] ? failure.reasons[0] : { key: 'ui.shell.tags.error', params: {} }
}
