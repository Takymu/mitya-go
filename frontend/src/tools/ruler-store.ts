import { useSyncExternalStore } from 'react'

import { haversineKm } from '../geo'
import type { MapPoint } from './registry'

export interface RulerMeasurement {
  id: number
  points: MapPoint[]
  closed: boolean
}

interface RulerState {
  measurements: RulerMeasurement[]
  draft: RulerMeasurement | null
}

let state: RulerState = { measurements: [], draft: null }
let nextId = 0
const listeners = new Set<() => void>()

export function currentRuler(): RulerState {
  return state
}

export function useRuler(): RulerState {
  return useSyncExternalStore(subscribe, currentRuler, currentRuler)
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

function publish(next: RulerState): void {
  state = next
  for (const listener of listeners) {
    listener()
  }
}

export function addRulerPoint(point: MapPoint): void {
  const draft = state.draft ?? { id: nextId++, points: [], closed: false }
  publish({ ...state, draft: { ...draft, points: [...draft.points, point] } })
}

export function finishRuler(closed = false): void {
  const draft = state.draft
  if (!draft || draft.points.length < 2) {
    return
  }
  publish({ measurements: [...state.measurements, { ...draft, closed }], draft: null })
}

export function settleRuler(): void {
  if (!state.draft) {
    return
  }
  if (state.draft.points.length >= 2) {
    finishRuler()
    return
  }
  cancelRuler()
}

export function cancelRuler(): void {
  publish({ ...state, draft: null })
}

export function undoRulerPoint(): void {
  const draft = state.draft
  if (!draft) {
    return
  }
  publish({ ...state, draft: draft.points.length > 1 ? { ...draft, points: draft.points.slice(0, -1) } : null })
}

export function moveRulerPoint(id: number, index: number, point: MapPoint): void {
  const move = (measurement: RulerMeasurement): RulerMeasurement => measurement.id === id
    ? { ...measurement, points: measurement.points.map((old, at) => at === index ? point : old) }
    : measurement
  publish({ measurements: state.measurements.map(move), draft: state.draft ? move(state.draft) : null })
}

export function removeRuler(id: number): void {
  publish({ measurements: state.measurements.filter((measurement) => measurement.id !== id), draft: state.draft?.id === id ? null : state.draft })
}

export function resetRuler(): void {
  publish({ measurements: [], draft: null })
}

export function rulerKm(points: readonly MapPoint[]): number {
  return points.slice(1).reduce((sum, point, index) => sum + haversineKm(
    [points[index].lat, points[index].lon],
    [point.lat, point.lon],
  ), 0)
}
