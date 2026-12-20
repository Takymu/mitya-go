import { describe, expect, it } from 'vitest'

import { dayRange } from '../src/sim'
import { fixture } from '../src/data/fixture-transport'
import { kernelDisplay } from '../src/data/kernel-display'
import type { Route, Scenario } from '../src/types'

const scenario = (shifts: [string, string][]) =>
  ({ engineers: shifts.map(([shift_start, shift_end], i) => ({ id: `E${i}`, shift_start, shift_end })) }) as unknown as Scenario

describe('границы дня симуляции', () => {
  it('начинает день с самой ранней смены', () => {
    expect(dayRange(scenario([['10:00', '22:00']]), [])).toEqual([600, 1320])
    expect(dayRange(scenario([['10:00', '22:00'], ['08:30', '17:30']]), [])).toEqual([510, 1320])
  })

  it('продлевает день до последнего визита', () => {
    const routes = [{ stops: [{ departure: '10:00', finish: '22:40' }] }] as unknown as Route[]
    expect(dayRange(scenario([['10:00', '22:00']]), routes)).toEqual([600, 1380])
  })

  it('uses the earliest first departure across routes and rounds down', () => {
    const routes = [
      { stops: [{ departure: '10:17', finish: '12:00' }], end_time: '12:00' },
      { stops: [{ departure: '09:43', finish: '13:00' }], end_time: '13:00' },
      { stops: [], end_time: '11:00' },
    ] as unknown as Route[]
    expect(dayRange(scenario([['08:00', '18:00']]), routes)).toEqual([570, 1080])
  })

  it('derives legacy departures from arrival and travel and includes the return', () => {
    const routes = [{ stops: [{ arrival: '10:08', travel_min: 25, finish: '15:00' }], end_time: '17:11' }] as unknown as Route[]
    expect(dayRange(scenario([['08:00', '16:00']]), routes)).toEqual([570, 1050])
  })

  it('rounds shift bounds when no route has a departure without extending to 18:00', () => {
    expect(dayRange(scenario([['10:12', '15:14']]), [{ stops: [], end_time: '15:00' }] as unknown as Route[])).toEqual([600, 930])
    expect(dayRange(scenario([]), [])).toEqual([540, 1080])
  })

  it('uses the kernel visit departures and validator route end', () => {
    const view = fixture('kernel.plan')
    view.engineers = view.engineers.map((engineer) => ({ ...engineer, fields: { ...engineer.fields, shift_start: '08:00', shift_end: '18:00' } }))
    const routes = Object.values(view.routes).filter((route) => route.visits.length > 0)
    routes.forEach((route, index) => {
      route.visits[0].depart = index === 1 ? 583 : 617
      route.end = index === 1 ? 1331 : 1080
    })
    const shown = kernelDisplay(view, null)!
    expect(dayRange(shown.scenario, shown.plan.routes)).toEqual([570, 1350])
  })
})
