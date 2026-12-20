import { describe, expect, it } from 'vitest'
import { countStatuses, cursorStates, type CursorPlan } from '../src/map/useCursorStates'
import type { Event } from '../src/kernel/types'

const OFFICE = { lat: 55.7, lon: 37.6, address: '' }
const V1 = { lat: 55.8, lon: 37.8, address: '' }
const V2 = { lat: 55.9, lon: 37.6, address: '' }

function visit(order_id: string, depart: number, arrive: number, start: number, finish: number) {
  return { order_id, depart, arrive, start, finish, travel_min: arrive - depart, travel_m: 1000, frozen: false }
}

const PLAN: CursorPlan = {
  engineers: [
    { id: 'E1', name: 'E1', mode: 'car', vehicle_id: null, fields: {}, start: OFFICE, ready_at: 540, window: { start: 540, end: 1080 } },
    { id: 'E2', name: 'E2', mode: 'car', vehicle_id: null, fields: {}, start: OFFICE, ready_at: 540, window: { start: 540, end: 1080 } },
  ],
  orders: [
    { id: 'V1', point: V1, fields: {}, window: null, service_min: 60 },
    { id: 'V2', point: V2, fields: {}, window: null, service_min: 60 },
  ],
  routes: {
    E1: {
      engineer_id: 'E1',
      visits: [visit('V1', 600, 620, 630, 690), visit('V2', 720, 750, 750, 810)],
      end: 840,
      break_span: [690, 720],
      distance_m: 2000,
      travel_min: 50,
      work_min: 120,
      wait_min: 10,
    },
  },
}

describe('cursorStates', () => {
  it('keeps an engineer at the start point before the first departure', () => {
    const { engineers } = cursorStates(PLAN, 560)

    expect(engineers.E1).toMatchObject({ status: 'idle', position: [55.7, 37.6], orderId: 'V1', until: 600, done: 0, total: 2 })
  })

  it('moves an engineer along the leg between departure and arrival', () => {
    const state = cursorStates(PLAN, 610).engineers.E1

    expect(state.status).toBe('moving')
    expect(state.until).toBe(620)
    expect(state.position?.[0]).toBeCloseTo(55.75)
    expect(state.position?.[1]).toBeCloseTo(37.7)
  })

  it('waits at the order before the visit starts and works on site after', () => {
    expect(cursorStates(PLAN, 625).engineers.E1).toMatchObject({ status: 'waiting', position: [55.8, 37.8], until: 630 })
    expect(cursorStates(PLAN, 650).engineers.E1).toMatchObject({ status: 'onsite', position: [55.8, 37.8], orderId: 'V1', until: 690 })
  })

  it('shows the planned break', () => {
    expect(cursorStates(PLAN, 700).engineers.E1).toMatchObject({ status: 'lunch', position: [55.8, 37.8], until: 720, done: 1 })
  })

  it('stops route interpolation throughout a break overlapping travel', () => {
    const plan = structuredClone(PLAN)
    plan.routes.E1.visits = [visit('V1', 770, 845, 845, 905)]
    plan.routes.E1.break_span = [780, 825]
    const before = cursorStates(plan, 780).engineers.E1
    const during = cursorStates(plan, 810).engineers.E1
    const after = cursorStates(plan, 835).engineers.E1

    expect(during.status).toBe('lunch')
    expect(during.position).toEqual(before.position)
    expect(during.position?.[0]).toBeCloseTo(55.7 + (55.8 - 55.7) / 3)
    expect(after.position?.[0]).toBeCloseTo(55.7 + (55.8 - 55.7) * 2 / 3)
  })

  it('ends the shift after the last visit and the shift end', () => {
    expect(cursorStates(PLAN, 1000).engineers.E1).toMatchObject({ status: 'idle', position: [55.9, 37.6], orderId: null, done: 2 })
    expect(cursorStates(PLAN, 1080).engineers.E1).toMatchObject({ status: 'done', orderId: null, until: null })
    expect(cursorStates(PLAN, 1080).engineers.E2).toMatchObject({ status: 'done', total: 0 })
  })

  it('treats an order as not started until the engineer departs to it', () => {
    expect([...cursorStates(PLAN, 599).pendingOrders]).toEqual(['V1', 'V2'])
    expect([...cursorStates(PLAN, 600).pendingOrders]).toEqual(['V2'])
    expect([...cursorStates(PLAN, 720).pendingOrders]).toEqual([])
  })

  it('counts engineers by every cursor status in a fixed order, zeros included', () => {
    expect(countStatuses(cursorStates(PLAN, 650).engineers)).toEqual([
      ['moving', 0],
      ['onsite', 1],
      ['waiting', 0],
      ['lunch', 0],
      ['idle', 1],
      ['delayed', 0],
      ['unavailable', 0],
      ['done', 0],
    ])
    expect(countStatuses({}).map(([status]) => status)).toEqual(['moving', 'onsite', 'waiting', 'lunch', 'idle', 'delayed', 'unavailable', 'done'])
  })

  it('applies availability events at the cursor time and includes them in the legend', () => {
    const events: Event[] = [
      { id: 'unavailable', at: 780, kind: 'engineer-unavailable', data: { engineer_id: 'E2' } },
      { id: 'delayed', at: 780, kind: 'engineer-delayed', data: { engineer_id: 'E1', minutes: 60 } },
    ]

    expect(cursorStates(PLAN, 779, {}, {}, events).engineers.E2.status).toBe('idle')
    expect(cursorStates(PLAN, 800, {}, {}, events).engineers.E1.status).toBe('onsite')
    const states = cursorStates(PLAN, 820, {}, {}, events).engineers
    expect(states.E1).toMatchObject({ status: 'delayed', until: 840 })
    expect(states.E2).toMatchObject({ status: 'unavailable', until: null })
    expect(countStatuses(states)).toContainEqual(['delayed', 1])
    expect(countStatuses(states)).toContainEqual(['unavailable', 1])
    expect(cursorStates(PLAN, 840, {}, {}, events).engineers.E1.status).toBe('idle')
  })

  it('moves an engineer along the road leg when the plan has route lines', () => {
    const road: Record<string, [number, number][][]> = { E1: [[[55.7, 37.6], [55.7, 37.8], [55.8, 37.8]]] }
    const state = cursorStates(PLAN, 610, road).engineers.E1

    expect(state.position?.[0]).toBeCloseTo(55.7, 2)
    expect(state.position?.[1]).toBeGreaterThan(37.7)
  })

  it('places a public transport engineer by the trip legs and names the current leg', () => {
    const trip = [
      { mode: 'walk', path: [[55.7, 37.6], [55.7, 37.7]] as [number, number][], text: { key: 'travel-transit.walk', params: { minutes: 5 } } },
      { mode: 'bus', path: [[55.7, 37.7], [55.8, 37.8]] as [number, number][], text: { key: 'travel-transit.ride', params: { mode: 'bus', line: '732', board: 'Высота', alight: 'X', wait: 5, minutes: 10 } } },
    ]
    const trips = { E1: { trips: [trip] } }
    expect(cursorStates(PLAN, 601, {}, trips).engineers.E1).toMatchObject({ status: 'moving', activity: 'Идёт пешком' })
    expect(cursorStates(PLAN, 605, {}, trips).engineers.E1).toMatchObject({ position: [55.7, 37.7], activity: 'Ждёт автобус 732 на «Высота»' })
    expect(cursorStates(PLAN, 609, {}, trips).engineers.E1).toMatchObject({ position: [55.7, 37.7], activity: 'Ждёт автобус 732 на «Высота»' })
    expect(cursorStates(PLAN, 615, {}, trips).engineers.E1).toMatchObject({ position: [55.75, 37.75], activity: 'Едет на автобусе 732' })
    expect(cursorStates(PLAN, 620, {}, trips).engineers.E1).toMatchObject({ status: 'waiting', position: [55.8, 37.8] })
  })
})
