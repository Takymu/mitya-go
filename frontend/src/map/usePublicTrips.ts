import { useContext, useEffect, useState } from 'react'

import { DataContext } from '../data/hooks'
import type { Transport } from '../data/store'
import type { LatLon } from '../geo'

export interface TripLeg {
  mode: string
  path: LatLon[]
  estimated?: boolean
  path_source?: string
  text?: { key: string; params: Record<string, string | number> }
}

export interface TripAnswer {
  trips: TripLeg[][]
}

export interface TripSegment {
  mode: 'foot' | 'public'
  path: LatLon[]
  estimated: boolean
}

export function publicTripSegments(answer: TripAnswer | undefined, fallback: LatLon[][], estimated: boolean[]): TripSegment[] {
  return Array.from({ length: Math.max(fallback.length, answer?.trips.length ?? 0) }).flatMap((_, index): TripSegment[] => {
    const legs = answer?.trips[index] ?? []
    const known = legs.filter((leg) => leg.path.length > 1)
    if (known.length) {
      return known.map((leg) => ({ mode: leg.mode === 'walk' ? 'foot' as const : 'public' as const, path: leg.path, estimated: leg.estimated ?? false }))
    }
    const path = fallback[index]
    return path?.length > 1 ? [{ mode: 'public' as const, path, estimated: estimated[index] ?? true }] : []
  })
}

const TRIP_CACHE_SIZE = 500
const tripCache = new Map<string, Promise<TripAnswer>>()

function tripId(points: LatLon[], dayId: string | null, planId: string | null): string {
  return JSON.stringify([points, dayId, planId])
}

function cachedTrip(transport: Transport, points: LatLon[], dayId: string | null, planId: string | null): Promise<TripAnswer> {
  const id = tripId(points, dayId, planId)
  const found = tripCache.get(id)
  if (found) {
    return found
  }
  const answer = transport.query<TripAnswer>('travel-transit.trip', { points, ...(dayId === null ? {} : { day_id: dayId, plan_id: planId }) })
  answer.catch(() => tripCache.delete(id))
  tripCache.set(id, answer)
  if (tripCache.size > TRIP_CACHE_SIZE) {
    tripCache.delete(tripCache.keys().next().value!)
  }
  return answer
}

export function usePublicTrips(routes: Record<string, LatLon[][]>, dayId: string | null, planId: string | null): Record<string, TripAnswer> {
  const transport = useContext(DataContext).transport
  const key = JSON.stringify([routes, dayId, planId])
  const [loaded, setLoaded] = useState<{ key: string; trips: Record<string, TripAnswer> }>({ key: '', trips: {} })

  useEffect(() => {
    let current = true
    const timers = new Set<number>()
    const entries: { engineerId: string; start: number; points: LatLon[] }[] = []
    for (const [engineerId, legs] of Object.entries(routes)) {
      legs.forEach((line, index) => {
        if (line.length < 2) {
          return
        }
        const origin = line[0]
        const destination = line[line.length - 1]
        const previous = entries[entries.length - 1]
        const end = previous?.points[previous.points.length - 1]
        if (previous?.engineerId === engineerId && previous.start + previous.points.length - 1 === index && end[0] === origin[0] && end[1] === origin[1]) {
          previous.points.push(destination)
        } else {
          entries.push({ engineerId, start: index, points: [origin, destination] })
        }
      })
    }
    void (async () => {
      const trips: Record<string, TripAnswer> = {}
      for (let index = 0; index < entries.length && current; index += 2) {
        const answers = await Promise.all(entries.slice(index, index + 2).map(async ({ engineerId, start, points }) => {
          let timer = 0
          try {
            const answer = await Promise.race([
              cachedTrip(transport, points, dayId, planId),
              new Promise<TripAnswer>((resolve) => {
                timer = window.setTimeout(() => {
                  tripCache.delete(tripId(points, dayId, planId))
                  resolve({ trips: points.slice(1).map(() => []) })
                }, 15_000)
                timers.add(timer)
              }),
            ])
            return { engineerId, start, answer }
          } catch {
            return { engineerId, start, answer: { trips: points.slice(1).map(() => []) } }
          } finally {
            window.clearTimeout(timer)
            timers.delete(timer)
          }
        }))
        if (current) {
          for (const { engineerId, start, answer } of answers) {
            const route = trips[engineerId] ?? { trips: routes[engineerId].map(() => []) }
            answer.trips.forEach((legs, index) => { route.trips[start + index] = legs })
            trips[engineerId] = { trips: [...route.trips] }
          }
          setLoaded({ key, trips: { ...trips } })
        }
      }
    })()
    return () => {
      current = false
      timers.forEach((timer) => window.clearTimeout(timer))
    }
  }, [key, transport])

  return loaded.key === key ? loaded.trips : {}
}
