// @vitest-environment jsdom
import { describe, expect, it } from 'vitest'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'

import { fixture } from '../src/data/fixture-transport'
import { kernelDisplay, kernelScenario } from '../src/data/kernel-display'
import { EngineerRoute, listedEngineers } from '../src/lists/EngineerList'

describe('kernel display', () => {
  const display = kernelDisplay(fixture('kernel.plan'), fixture('kernel.paths'))

  it('shows the kernel plan as the planner scenario with the validator times', () => {
    expect(display).not.toBeNull()
    expect(display!.plan.id).toBe('p-0102')
    expect(display!.plan.params.plugins).toEqual(fixture('kernel.plan').plan!.params.plugins)
    expect(display!.scenario.id).toBe('demo')
    expect(display!.scenario.orders).toHaveLength(fixture('kernel.plan').orders.length)
    expect(display!.scenario.engineers[0]).toMatchObject({ id: 'E01', skills: ['local', 'connection'], transport: 'public' })

    const stop = display!.plan.routes.flatMap((route) => route.stops).find((item) => item.order_id === 'V-045')!
    expect(stop).toMatchObject({ arrival: '11:13', start: '12:00', finish: '12:30', travel_min: 3, wait_min: 47 })
  })

  it('marks an engineer whose start is his home as starting from home', () => {
    const view = fixture('kernel.plan')
    const [first, second] = view.engineers
    const home = { address: 'Дом', lat: 55.81, lon: 37.52 }
    view.engineers = [
      { ...first, start: home, fields: { ...first.fields, home } },
      { ...second, fields: { ...second.fields, home } },
      ...view.engineers.slice(2),
    ]

    const engineers = kernelScenario(view).engineers
    expect(engineers[0].start_mode).toBe('home')
    expect(engineers[1].start_mode).not.toBe('home')
  })

  it('keeps minute-based windows on frozen visits after an emergency', () => {
    const view = fixture('kernel.plan')
    view.routes.E01 = { ...view.routes.E02, engineer_id: 'E01' }
    view.plan!.routes.E01 = view.plan!.routes.E02
    const visit = view.routes.E01.visits[0]
    const order = view.orders.find((item) => item.id === visit.order_id)!
    order.fields.window_start = 660
    order.fields.window_end = 780
    order.window = null
    Object.assign(visit, { arrive: 720, start: 720, finish: 750, frozen: true })

    const shown = kernelDisplay(view, null)!

    expect(shown.scenario.orders.find((item) => item.id === order.id)).toMatchObject({ window_start: '11:00', window_end: '13:00' })
    expect(shown.plan.routes.find((route) => route.engineer_id === 'E01')!.stops[0]).toMatchObject({ locked: true, late_min: 0 })

    visit.start = 785
    expect(kernelDisplay(view, null)!.plan.routes.find((route) => route.engineer_id === 'E01')!.stops[0].late_min).toBe(5)
  })

  it.each([624, 720])('does not label a pinned visit at minute %s as late since midnight', (start) => {
    const view = fixture('kernel.plan')
    view.routes.E01 = { ...view.routes.E02, engineer_id: 'E01' }
    view.plan!.routes.E01 = view.plan!.routes.E02
    const visit = view.routes.E01.visits[0]
    const order = view.orders.find((item) => item.id === visit.order_id)!
    Object.assign(order, { window: null, fields: { ...order.fields, window_start: 600, window_end: 780 } })
    Object.assign(visit, { start, arrive: start, finish: start + 30, frozen: true })

    const display = kernelDisplay(view, null)!
    const route = display.plan.routes.find((route) => route.engineer_id === 'E01')!
    expect(route.stops[0].late_min).toBe(0)
    const html = renderToStaticMarkup(createElement(EngineerRoute, {
      route, color: 'var(--signal)', orders: Object.fromEntries(display.scenario.orders.map((order) => [order.id, order])), selectedOrder: null, onSelectOrder: () => undefined,
    }))
    expect(html).toContain('stop locked')
    expect(html).not.toContain('class="late"')
  })

  it('carries the kernel metrics and route geometry into the map and the tray', () => {
    expect(display!.plan.metrics.assigned).toBe(10)
    expect(display!.plan.metrics.urgent_assigned).toBe(1)
    expect(display!.plan.metrics.engineers_used).toBe(3)
    expect(display!.plan.metrics.distance_total_km).toBeCloseTo(69.61)

    expect(display!.geometry.legs.E07).toHaveLength(4)
    expect(display!.geometry.routes.E07.length).toBeGreaterThan(2)
    expect(display!.geometry.available).toBe(true)
  })

  it('recognizes kernel reserve profiles and leaves unused reserves out of the engineers tab', () => {
    const view = fixture('kernel.plan')
    const prototype = view.engineers[0]
    view.engineers = Array.from({ length: 12 }, (_, index) => ({ ...prototype, id: `E${String(index + 1).padStart(2, '0')}` }))
    const reserve = { ...prototype, id: 'R-E01-X001', fields: { ...prototype.fields, rating_tier: 'excellent' } }
    view.engineers.push(reserve)
    const { scenario, plan } = kernelDisplay(view, null)!
    const listed = (selected: string | null = null) => listedEngineers(scenario, plan, null, selected, '').flatMap((place) => place.engineers.map((engineer) => engineer.id))

    expect(scenario.engineers.at(-1)?.reserve).toBe(true)
    expect(view.engineers).toHaveLength(13)
    expect(listed()).toHaveLength(12)
    expect(listed()).not.toContain(reserve.id)
    expect(listed(reserve.id)).toContain(reserve.id)

    plan.routes.push({ ...plan.routes[0], engineer_id: reserve.id })
    expect(listed()).toContain(reserve.id)
  })

  it('counts emergencies by urgent priority only, never by skill', () => {
    const view = fixture('kernel.plan')
    const urgent = view.orders.find((order) => order.id === 'SOS-1407')!
    const extra = ['SOS-2001', 'SOS-2002'].map((id) => ({ ...structuredClone(urgent), id, fields: { ...urgent.fields, skill: 'local' } }))
    const emergencySkill = { ...structuredClone(urgent), id: 'V-EMERGENCY', fields: { ...urgent.fields, priority: 'normal', skill: 'emergency' } }
    view.orders = [...view.orders.filter((order) => order.id !== 'SOS-1407'), { ...urgent, fields: { ...urgent.fields, skill: 'local' } }, ...extra, emergencySkill]
    view.metrics = view.metrics.map((metric) => (metric.key === 'coverage-tiers.emergencies' ? { ...metric, value: 3 } : metric))

    const shown = kernelDisplay(view, fixture('kernel.paths'))

    expect(shown!.plan.metrics.urgent_total).toBe(3)
    expect(shown!.plan.metrics.urgent_assigned).toBe(3)
    expect(shown!.scenario.orders.find((order) => order.id === 'V-EMERGENCY')!.priority).toBe('normal')
  })

  it('reads the emergency coverage under the key the current validator emits', () => {
    const view = fixture('kernel.plan')
    view.metrics = view.metrics.map((metric) => (metric.key === 'coverage-tiers.emergencies' ? { ...metric, key: 'coverage-tiers.emergency' } : metric))
    const current = kernelDisplay(view, fixture('kernel.paths'))

    expect(current!.plan.metrics.urgent_assigned).toBe(1)
  })

  it('takes the validator travel and leaves unavailable metrics missing', () => {
    expect(display!.plan.metrics.travel_min_total).toBe(139)
    expect(display!.plan.metrics.rescheduled).toBeNull()
    expect(display!.plan.metrics.late_risk).toBeNull()
    expect(display!.plan.metrics.utilization_by_engineer).toBeNull()
  })

  it('drops geometry whose plan version does not match the view', () => {
    const paths = { ...fixture('kernel.paths'), plan: { id: 'p-0102', version: 1 } }
    const stale = kernelDisplay(fixture('kernel.plan'), paths)

    expect(stale!.geometry.legs).toEqual({})
    expect(stale!.plan.routes[0].stops[0].travel_path).toBeUndefined()
  })

  it('keeps the kernel reasons and notes reachable for the lists', () => {
    expect(display!.plan.unassigned[0].order_id).toBe('V-039')
    expect(display!.plan.routes.find((route) => route.engineer_id === 'E07')!.stops.at(-1)).toMatchObject({ order_id: 'SOS-1407', locked: false })
  })
})
