import { useCallback, useEffect, useSyncExternalStore } from 'react'

import type { PathsView, PlanView } from '../kernel/types'
import { queryKey, type DataStore, type Loaded } from './store'

const BATCH_SIZE = 2

interface PathSession {
  started: boolean
  consumers: number
  cancelled: boolean
  value: Loaded<PathsView>
}

export function usePathBatches(store: DataStore, dayId: string | null, view: Loaded<PlanView>): Loaded<PathsView> {
  const revision = useSyncExternalStore(store.subscribeRevision, store.revision, store.revision)
  const plan = view.data?.plan
  const key = queryKey('path-batches', { dayId, plan: plan?.id, version: plan?.version, revision })
  const session = store.session<PathSession>(key, () => ({
    started: false,
    consumers: 0,
    cancelled: false,
    value: { state: 'loading', data: plan ? { plan: { id: plan.id, version: plan.version }, legs: {}, estimated: {}, detours: {} } : null, error: null },
  }))
  const subscribe = useCallback((listener: () => void) => store.subscribe(key, listener), [store, key])
  const snapshot = () => session.value
  const loaded = useSyncExternalStore(subscribe, snapshot, snapshot)

  useEffect(() => {
    session.consumers += 1
    return () => {
      session.consumers -= 1
      queueMicrotask(() => {
        if (session.consumers === 0) {
          session.cancelled = true
          store.deleteSession(key, session)
        }
      })
    }
  }, [store, key, session])

  useEffect(() => {
    if (!dayId || !plan || !view.data || session.started) {
      return
    }
    session.started = true
    const current = view.data
    const engineers = Object.entries(plan.routes).filter(([, stops]) => stops.length).map(([id]) => id)
    void (async () => {
      for (let index = 0; index < engineers.length; index += BATCH_SIZE) {
        const ids = engineers.slice(index, index + BATCH_SIZE)
        const answer = await store.load('kernel.paths', { day_id: dayId, plan_id: plan.id, engineer_ids: ids })
        if (session.cancelled) {
          return
        }
        const fallback = failedPaths(current, ids)
        const data = answer.data?.plan?.id === plan.id && answer.data.plan.version === plan.version ? answer.data : fallback
        session.value = {
          state: index + BATCH_SIZE >= engineers.length ? 'ready' : 'loading',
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
      if (!engineers.length) {
        session.value = { ...session.value, state: 'ready' }
        store.emit(key)
      }
    })()
  }, [store, dayId, plan, view.data, session, key])

  if (!plan) {
    return { state: view.state, data: view.state === 'ready' ? { plan: null, legs: {}, estimated: {}, detours: {} } : null, error: view.error }
  }
  return view.state === 'error' || view.state === 'off' ? { ...view, data: null } : loaded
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
