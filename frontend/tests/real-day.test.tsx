// @vitest-environment jsdom
import { renderToString } from 'react-dom/server'
import { describe, expect, it } from 'vitest'

import { fixture } from '../src/data/fixture-transport'
import { kernelDisplay } from '../src/data/kernel-display'
import { FieldMark } from '../src/inspector/EngineerCard'
import type { DayView, FieldView } from '../src/kernel/types'
import { completedActual, fieldPaths, fieldRows, markAge, realEngineerStates } from '../src/day/real-day'
import { cursorStates } from '../src/map/useCursorStates'
import type { TripLeg } from '../src/map/usePublicTrips'

const DAY = fixture('kernel.day') as DayView
const FIELD = fixture('kernel.field') as FieldView

function addressOf(orderId: string): string {
  return `адрес ${orderId}`
}

describe('real day from kernel.field', () => {
  it('takes positions and statuses from facts, not from the planned timetable', () => {
    const states = realEngineerStates(DAY, FIELD)

    expect(states.E01.status).toBe('moving')
    expect(states.E01.position).toEqual([55.754, 37.615])
    expect(states.E01.orderId).toBe('V-057')
    expect(states.E02.status).toBe('idle')
    expect(states.E02.position).toBeNull()
    expect(DAY.engineers.E02.status).toBe('waiting')
  })

  it('counts finished visits only', () => {
    expect([...completedActual(DAY)]).toEqual([])

    const finished = structuredClone(DAY)
    finished.actual.E02.visits[0].finished = true
    finished.actual.E02.visits[1].finished = false

    expect([...completedActual(finished)]).toEqual(['V-012'])
  })

  it('uses the planned transit phase at the day clock while keeping GPS coordinates', () => {
    const plan = fixture('kernel.plan')
    plan.routes.E01 = { ...plan.routes.E02, engineer_id: 'E01' }
    const visit = plan.routes.E01.visits[0]
    Object.assign(visit, { depart: 540, arrive: 570, start: 570, finish: 600 })
    const field = structuredClone(FIELD)
    field.engineers.E01.status = { order_id: visit.order_id, status: 'departed', t_s: 540 * 60 }
    const legs: TripLeg[] = [
      { mode: 'walk', path: [[0, 0], [0, 1]], text: { key: 'travel-transit.walk', params: { minutes: 4 } } },
      { mode: 'bus', path: [[0, 1], [0, 3]], text: { key: 'travel-transit.ride', params: { line: '123', board: 'Школа', wait: 6, minutes: 10 } } },
      { mode: 'walk', path: [[0, 3], [0, 4]], text: { key: 'travel-transit.walk', params: { minutes: 2 } } },
      { mode: 'metro', path: [[0, 4], [0, 5]], text: { key: 'travel-transit.ride', params: { line: '3', board: 'Парк', wait: 3, minutes: 3 } } },
      { mode: 'walk', path: [[0, 5], [0, 6]], text: { key: 'travel-transit.walk', params: { minutes: 2 } } },
    ]
    const at = (minute: number) => {
      const day = { ...DAY, at_s: minute * 60 }
      const planned = cursorStates(plan, day.at_s / 60, {}, { E01: { trips: [legs] } })
      return realEngineerStates(day, field, [], planned.engineers).E01
    }

    for (const [minute, activity] of [[542, 'Идёт пешком'], [545, 'Ждёт автобус 123 на «Школа»'], [555, 'Едет на автобусе 123'], [561, 'Идёт пешком'], [566.5, 'Едет на метро, линия 3'], [569, 'Идёт пешком']] as const) {
      expect(at(minute)).toMatchObject({ status: 'moving', position: [55.754, 37.615], activity })
    }
    expect(at(570).activity).toBeUndefined()
    field.engineers.E01.status = { order_id: visit.order_id, status: 'started', t_s: 542 * 60 }
    expect(at(545).activity).toBeUndefined()
    field.engineers.E01.status = { order_id: 'another-order', status: 'departed', t_s: 542 * 60 }
    expect(at(545).activity).toBeUndefined()
  })

  it('shows a completed visit as idle while other assigned jobs remain', () => {
    const field = structuredClone(FIELD)
    field.engineers.E01.status = { order_id: 'V-057', status: 'finished', t_s: DAY.at_s }

    expect(realEngineerStates(DAY, field).E01.status).toBe('idle')
    expect(fieldRows(DAY, field, addressOf).find((row) => row.engineerId === 'E01')?.status).toBe('idle')
  })

  it('counts assigned jobs independently of attempted visits', () => {
    const day = structuredClone(DAY)
    const visit = { ...day.actual.E02.visits[0], finished: true }
    day.actual.E02.visits = [{ ...visit, finished: false }, visit, { ...visit }]
    const assigned = kernelDisplay(fixture('kernel.plan'), null)!.plan.routes.find((route) => route.engineer_id === 'E02')!
    const stops = Array.from({ length: 5 }, (_, index) => ({ ...assigned.stops[0], order_id: `job-${index}` }))
    const states = realEngineerStates(day, FIELD, [{ ...assigned, stops }])

    expect(states.E02).toMatchObject({ done: 1, total: 5 })
  })

  it('counts silence from the last mark and calls it offline after five minutes', () => {
    expect(markAge(51600, 51300)).toEqual({ minutes: 5, stale: false })
    expect(markAge(51601, 51300)).toEqual({ minutes: 5, stale: true })
    expect(markAge(51600, null)).toEqual({ minutes: null, stale: false })
  })

  it('lists the latest fact status and mark per engineer, newest first', () => {
    const rows = fieldRows(DAY, FIELD, addressOf)

    expect(rows.map((row) => row.engineerId)).toEqual(['E01', 'E02', 'E07', 'E10'])
    expect(rows[0]).toMatchObject({
      status: 'moving',
      position: [55.754, 37.615],
      address: 'адрес V-057',
      orderId: 'V-057',
      lastSeenS: 29760,
    })
    expect(rows[0].mark).toEqual({ minutes: 364, stale: true })
    expect(rows.slice(1).map((row) => [row.engineerId, row.status, row.position, row.lastSeenS])).toEqual([
      ['E02', 'idle', null, null],
      ['E07', 'idle', null, null],
      ['E10', 'idle', null, null],
    ])
  })

  it('draws the raw GPS marks as the travelled line and never planned legs', () => {
    const paths = fieldPaths(FIELD)

    expect(paths).not.toBeNull()
    expect(paths!.plan).toBeNull()
    expect(paths!.legs.E01).toEqual([[[55.752, 37.611], [55.754, 37.615]]])
    expect(paths!.estimated.E01).toEqual([false])
    expect(paths!.legs.E02).toBeUndefined()
    expect(fieldPaths(null)).toBeNull()
  })
})

describe('field mark', () => {
  it('shows the last mark time and the silence after five minutes', () => {
    const html = renderToString(<FieldMark mark={{ lastSeenS: 51240, stale: true, minutes: 6 }} />)

    expect(html).toContain('Отметка 14:14')
    expect(html).toContain('Нет связи 6 мин')
  })

  it('shows no silence warning while the mark is fresh', () => {
    const html = renderToString(<FieldMark mark={{ lastSeenS: 51540, stale: false, minutes: 1 }} />)

    expect(html).toContain('Отметка 14:19')
    expect(html).not.toContain('Нет связи')
  })
})
