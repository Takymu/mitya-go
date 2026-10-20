import { useContext, useEffect, useState } from 'react'

import { DataContext } from '../data/hooks'
import type { LatLon } from '../geo'

export interface TripLeg {
  mode: string
  path: LatLon[]
  estimated?: boolean
  path_source?: string
}

export interface TripAnswer {
  trips: TripLeg[][]
}

export interface TripSegment {
  mode: 'foot' | 'public'
  path: LatLon[]
  estimated: boolean
}

export function publicTripSegments(answer: TripAnswer, fallback: LatLon[][], estimated: boolean[]): TripSegment[] {
  return answer.trips.flatMap((legs, index): TripSegment[] => {
    const known = legs.filter((leg) => leg.path.length > 1)
    if (known.length) {
      return known.map((leg) => ({ mode: leg.mode === 'walk' ? 'foot' as const : 'public' as const, path: leg.path, estimated: leg.estimated ?? false }))
    }
    const path = fallback[index]
    return path?.length > 1 ? [{ mode: 'public' as const, path, estimated: estimated[index] ?? true }] : []
  })
}

export function usePublicTrips(routes: Record<string, LatLon[]>, dayId: string | null, planId: string | null): Record<string, TripAnswer> {
  const transport = useContext(DataContext).transport
  const key = JSON.stringify([routes, dayId, planId])
  const [loaded, setLoaded] = useState<{ key: string; trips: Record<string, TripAnswer> }>({ key: '', trips: {} })

  useEffect(() => {
    let current = true
    const entries = Object.entries(routes)
    void (async () => {
      const trips: Record<string, TripAnswer> = {}
      for (let index = 0; index < entries.length && current; index += 2) {
        const answers = await Promise.all(entries.slice(index, index + 2).map(async ([engineerId, points]) => {
          try {
            const answer = await transport.query<TripAnswer>('travel-transit.trip', {
              points,
              ...(dayId === null ? {} : { day_id: dayId, plan_id: planId }),
            })
            return [engineerId, answer] as const
          } catch {
            return [engineerId, { trips: points.slice(1).map(() => []) }] as const
          }
        }))
        if (current) {
          Object.assign(trips, Object.fromEntries(answers))
          setLoaded({ key, trips: { ...trips } })
        }
      }
    })()
    return () => { current = false }
  }, [key, transport])

  return loaded.key === key ? loaded.trips : {}
}
