import { describe, expect, it } from 'vitest'

import type { TripLeg } from '../src/map/usePublicTrips'
import { engineerState } from '../src/sim'
import type { Engineer, Order, Route, Scenario } from '../src/types'

const engineer = { id: 'E', name: 'Иванов', transport: 'public', shift_start: '08:00', shift_end: '18:00', start: { lat: 0, lon: 0 } } as unknown as Engineer
const scenario = { engineers: [engineer], office: { lat: 0, lon: 0 } } as unknown as Scenario
const orders = { A: { id: 'A', lat: 0, lon: 6 } } as unknown as Record<string, Order>
const route = {
  engineer_id: 'E',
  stops: [{ order_id: 'A', departure: '09:00', arrival: '09:30', start: '09:30', finish: '10:00', travel_min: 30 }],
} as unknown as Route

const walk = (minutes: number, path: [number, number][]): TripLeg => ({ mode: 'walk', path, text: { key: 'travel-transit.walk', params: { minutes } } })
const ride = (mode: string, line: string, board: string, wait: number, minutes: number, path: [number, number][]): TripLeg => ({
  mode,
  path,
  text: { key: 'travel-transit.ride', params: { mode, line, board, alight: 'X', wait, minutes } },
})

const change: TripLeg[] = [
  walk(4, [[0, 0], [0, 1]]),
  ride('bus', '123', 'Школа', 6, 10, [[0, 1], [0, 3]]),
  walk(2, [[0, 3], [0, 4]]),
  ride('metro', '3', 'Измайловская', 3, 3, [[0, 4], [0, 5]]),
  walk(2, [[0, 5], [0, 6]]),
]

function at(clock: number, legs: TripLeg[]) {
  return engineerState(clock, engineer, route, [[[0, 0], [0, 6]]], scenario, orders, undefined, [legs])
}

describe('public transport legs in the day simulation', () => {
  it('walks to the stop, waits, rides, changes and walks to the customer by the planned minutes', () => {
    const minute = 9 * 60
    expect(at(minute + 2, change)).toMatchObject({ status: 'moving', position: [0, 0.5], activity: 'Идёт пешком' })
    expect(at(minute + 4, change)).toMatchObject({ position: [0, 1], activity: 'Ждёт автобус 123 на «Школа»' })
    expect(at(minute + 9, change)).toMatchObject({ position: [0, 1], activity: 'Ждёт автобус 123 на «Школа»' })
    expect(at(minute + 15, change)).toMatchObject({ position: [0, 2], activity: 'Едет на автобусе 123' })
    expect(at(minute + 21, change)).toMatchObject({ position: [0, 3.5], activity: 'Идёт пешком' })
    expect(at(minute + 23, change)).toMatchObject({ position: [0, 4], activity: 'Ждёт поезд, линия 3, на «Измайловская»' })
    expect(at(minute + 26.5, change)).toMatchObject({ position: [0, 4.5], activity: 'Едет на метро, линия 3' })
    expect(at(minute + 29, change)).toMatchObject({ position: [0, 5.5], activity: 'Идёт пешком' })
    expect(at(minute + 30, change)).toMatchObject({ status: 'onsite', position: [0, 6] })
  })

  it('stretches shorter legs over the planned travel window', () => {
    const short = [walk(2, [[0, 0], [0, 1]]), ride('tram', '7', 'Парк', 3, 10, [[0, 1], [0, 6]])]
    expect(at(9 * 60 + 2, short)).toMatchObject({ position: [0, 0.5] })
    expect(at(9 * 60 + 6, short).activity).toBe('Ждёт трамвай 7 на «Парк»')
    expect(at(9 * 60 + 20, short)).toMatchObject({ position: [0, 3.5], activity: 'Едет на трамвае 7' })
  })

  it('moves evenly along the line while the legs are not loaded', () => {
    const state = engineerState(9 * 60 + 15, engineer, route, [[[0, 0], [0, 6]]], scenario, orders, undefined)
    expect(state).toMatchObject({ position: [0, 3] })
    expect(state.activity).toBeUndefined()
  })
})
