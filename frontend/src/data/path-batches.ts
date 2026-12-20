import { useCallback, useEffect, useSyncExternalStore } from 'react'

import type { PathsView, PlanView } from '../kernel/types'
import { queryKey, type DataStore, type Loaded } from './store'

const BATCH_SIZE = 2
const CONCURRENT_BATCHES = 2
const KEPT_SESSIONS = 20
const RETRY_MS = 35_000
const RETRIES = 3
const keptKeys = new WeakMap<DataStore, string[]>()

export type PathPriority = (points: [number, number][]) => boolean

interface PathSession {
  started: boolean
  consumers: number
  cancelled: boolean
  value: Loaded<PathsView>
  priority?: PathPriority
}

export function usePathBatches(store: DataStore, dayId: string | null, view: Loaded<PlanView>, priority?: PathPriority): Loaded<PathsView> {
  const plan = view.data?.plan
  const key = queryKey('path-batches', { dayId, plan: plan?.id, version: plan?.version })
  const session = store.session<PathSession>(key, () => {
    keep(store, key)
    return {
      started: false,
      consumers: 0,
      cancelled: false,
      value: { state: 'loading', data: plan ? { plan: { id: plan.id, version: plan.version }, legs: {}, estimated: {}, detours: {} } : null, error: null },
    }
  })
  if (priority) {
    session.priority = priority
  }
  const subscribe = useCallback((listener: () => void) => store.subscribe(key, listener), [store, key])
  const snapshot = () => session.value
  const loaded = useSyncExternalStore(subscribe, snapshot, snapshot)

  useEffect(() => {
    session.consumers += 1
    return () => {
      session.consumers -= 1
    }
  }, [session])

  useEffect(() => {
    if (!dayId || !plan || !view.data || session.started) {
      return
    }
    session.started = true
    const current = view.data
    const engineers = Object.entries(plan.routes).filter(([, stops]) => stops.length).map(([id]) => id)
    const total = engineers.length
    const points = new Map(current.orders.map((order) => [order.id, order.point]))
    const routePoints = new Map(current.engineers.map((engineer) => [engineer.id, [engineer.start, ...(plan.routes[engineer.id] ?? []).map((id) => points.get(id))]
      .filter((point) => point != null).map((point): [number, number] => [point.lat, point.lon])]))
    let completed = 0
    const estimated = new Set<string>()
    const merge = (data: PathsView, fallback: PathsView, state: Loaded<PathsView>['state']) => {
      session.value = {
        state,
        data: {
          plan: { id: plan.id, version: plan.version },
          legs: { ...session.value.data?.legs, ...fallback.legs, ...data.legs },
          estimated: { ...session.value.data?.estimated, ...fallback.estimated, ...data.estimated },
          detours: { ...session.value.data?.detours, ...data.detours },
        },
        error: null,
      }
      store.emit(key)
    }
    const note = (data: PathsView, ids: string[]) => {
      for (const id of ids) {
        if ((data.estimated[id] ?? [true]).some(Boolean)) estimated.add(id)
      }
    }
    const retry = async (attempt: number) => {
      if (!estimated.size || attempt > RETRIES || session.cancelled) return
      await new Promise((resolve) => setTimeout(resolve, RETRY_MS))
      const ids = [...estimated]
      estimated.clear()
      for (let index = 0; index < ids.length && !session.cancelled; index += BATCH_SIZE) {
        const batch = ids.slice(index, index + BATCH_SIZE)
        const answer = await store.transport.query<PathsView>('kernel.paths', { day_id: dayId, plan_id: plan.id, engineer_ids: batch }).catch(() => null)
        if (answer?.plan?.id === plan.id && answer.plan.version === plan.version && !session.cancelled) {
          merge(answer, answer, session.value.state)
          note(answer, batch)
        } else {
          batch.forEach((id) => estimated.add(id))
        }
      }
      return retry(attempt + 1)
    }
    const worker = async () => {
      while (engineers.length && !session.cancelled) {
        const visible = engineers.filter((id) => session.priority?.(routePoints.get(id) ?? []))
        const ids = (visible.length ? visible : engineers).slice(0, BATCH_SIZE)
        for (const id of ids) {
          engineers.splice(engineers.indexOf(id), 1)
        }
        const answer = await store.load('kernel.paths', { day_id: dayId, plan_id: plan.id, engineer_ids: ids })
        if (session.cancelled) {
          return
        }
        const fallback = failedPaths(current, ids)
        const data = answer.data?.plan?.id === plan.id && answer.data.plan.version === plan.version ? answer.data : fallback
        completed += ids.length
        merge(data, fallback, completed === total ? 'ready' : 'loading')
        note(data, ids)
      }
    }
    setTimeout(() => {
      if (!engineers.length) {
        session.value = { ...session.value, state: 'ready' }
        store.emit(key)
      }
      void Promise.all(Array.from({ length: CONCURRENT_BATCHES }, worker)).then(() => retry(1))
    }, 0)
  }, [store, dayId, plan, view.data, session, key])

  if (!plan) {
    return { state: view.state, data: view.state === 'ready' ? { plan: null, legs: {}, estimated: {}, detours: {} } : null, error: view.error }
  }
  return view.state === 'error' || view.state === 'off' ? { ...view, data: null } : loaded
}

function keep(store: DataStore, key: string) {
  const keys = keptKeys.get(store) ?? []
  keptKeys.set(store, keys)
  keys.push(key)
  while (keys.length > KEPT_SESSIONS) {
    const oldest = keys.shift()!
    const session = store.session<PathSession | null>(oldest, () => null)
    if (session && session.consumers === 0) {
      session.cancelled = true
      store.deleteSession(oldest, session)
    } else if (session) {
      keys.push(oldest)
      break
    }
  }
}

function failedPaths(view: PlanView, ids: string[]): PathsView {
  const legs: PathsView['legs'] = {}
  for (const id of ids) {
    let previous = view.engineers.find((engineer) => engineer.id === id)?.start ?? null
    legs[id] = (view.plan?.routes[id] ?? []).map((orderId) => {
      const point = view.orders.find((order) => order.id === orderId)?.point ?? previous
      const line: [number, number][] = previous && point ? [[previous.lat, previous.lon], [point.lat, point.lon]] : []
      previous = point
      return line
    })
  }
  return { plan: view.plan, legs, estimated: Object.fromEntries(ids.map((id) => [id, legs[id].map(() => true)])), detours: {} }
}
