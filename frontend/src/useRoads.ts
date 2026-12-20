import { useCallback, useEffect, useRef, useState } from 'react'

import { api } from './api'
import { routeSequenceKey } from './derive'
import { geometryFor } from './geo'
import type { Plan, PlanGeometry } from './types'

const NO_ROADS: PlanGeometry = { available: false, source: '', profile: '', routes: {}, legs: {}, errors: [] }

export function useRoads(geometryPlan: Plan | null, variantPlans: Record<string, Plan>) {
  const [roads, setRoads] = useState<Record<string, PlanGeometry>>({})
  const loading = useRef(new Set<string>())
  const generation = useRef(0)

  useEffect(() => {
    const wanted = [geometryPlan, ...Object.values(variantPlans)].filter((plan): plan is Plan => plan !== null)
    for (const target of wanted) {
      const key = routeSequenceKey(target)
      if (key in roads || loading.current.has(key)) {
        continue
      }
      loading.current.add(key)
      const started = generation.current
      void (async () => {
        const engineers = target.routes.filter((route) => route.stops.length).map((route) => route.engineer_id)
        let geometry: PlanGeometry = { ...NO_ROADS, loading: true }
        for (let index = 0; index < engineers.length; index += 2) {
          const ids = engineers.slice(index, index + 2)
          const result = await api.geometry(target.id, ids).catch(() => NO_ROADS)
          if (generation.current !== started) {
            return
          }
          const legs = Object.fromEntries(ids.map((id) => [id, result.legs[id] ?? target.routes.find((route) => route.engineer_id === id)!.stops.map((stop) => stop.travel_path ?? [])]))
          geometry = {
            ...result,
            available: geometry.available || result.available,
            loading: index + 2 < engineers.length,
            legs: { ...geometry.legs, ...legs },
            routes: { ...geometry.routes, ...result.routes },
            estimated: { ...geometry.estimated, ...Object.fromEntries(ids.map((id) => [id, legs[id].map((line) => line.length <= 2)])) },
            errors: [...geometry.errors, ...result.errors],
          }
          const current = geometry
          setRoads((known) => ({ ...known, [key]: current }))
        }
        loading.current.delete(key)
      })()
    }
  }, [geometryPlan, variantPlans, roads])

  const roadsFor = (plan: Plan | null) => geometryFor(roads, plan)
  const resetRoads = useCallback(() => {
    generation.current += 1
    loading.current.clear()
    setRoads({})
  }, [])

  return { roadsFor, resetRoads }
}
