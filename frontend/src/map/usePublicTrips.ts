import { useContext, useEffect, useState } from 'react'

import { DataContext } from '../data/hooks'
import type { LatLon } from '../geo'

export interface TripLeg {
  mode: string
  path: LatLon[]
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
      return known.map((leg) => ({ mode: leg.mode === 'walk' ? 'foot' as const : 'public' as const, path: leg.path, estimated: false }))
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
    Promise.all(entries.map(async ([engineerId, points]) => {
      try {
        const answer = await transport.query<TripAnswer>('travel-transit.trip', {
          points,
          ...(dayId === null ? {} : { day_id: dayId, plan_id: planId }),
        })
        return [engineerId, answer] as const
      } catch {
        return null
      }
    })).then((answers) => {
      if (current) {
        setLoaded({ key, trips: Object.fromEntries(answers.filter((item) => item !== null)) })
      }
    })
    return () => { current = false }
  }, [key, transport])

  return loaded.key === key ? loaded.trips : {}
}
