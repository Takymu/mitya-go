import { describe, expect, it } from 'vitest'

import { dayAlerts } from '../src/day/alerts'
import { steppedIndex } from '../src/day/roving'
import type { SimEvent } from '../src/sim'
import type { Plan, PlanEvent, Scenario } from '../src/types'
import { planChanges } from '../src/variant-diff'

const order = (id: string, priority: string, tier: number) => ({ id, priority, priority_tier: tier, district: 'Восток' })
const scenario = {
  orders: [order('A1', 'urgent', 1), order('R1', 'normal', 3), order('R2', 'normal', 3)],
  engineers: [{ id: 'E1', name: 'Иванов' }, { id: 'E2', name: 'Петров' }],
} as unknown as Scenario

const routes = (stops: Record<string, [string, string][]>) =>
  Object.entries(stops).map(([engineer_id, list]) => ({ engineer_id, stops: list.map(([order_id, start]) => ({ order_id, start, finish: start, late_min: 0 })) }))

const plan = (unassigned: string[], late = 0) =>
  ({
    routes: routes({ E1: [['R3', '10:00']] }),
    unassigned: unassigned.map((id) => ({ order_id: id, reason: 'нет свободного инженера' })),
    metrics: { late_risk: late },
  }) as unknown as Plan

const urgent: PlanEvent = { type: 'urgent_order', time: '14:07', order: { id: 'SOS-100' } } as PlanEvent
const delay: PlanEvent = { type: 'engineer_delayed', time: '11:10', engineer_id: 'E1', minutes: 30 }

const simEvent = (event: PlanEvent, status: SimEvent['status'], extra: Partial<SimEvent> = {}): SimEvent => ({
  id: `${event.type}:${event.time}`,
  event,
  source: 'scenario',
  status,
  ...extra,
})

const groups = (sections: ReturnType<typeof dayAlerts>) => sections.map((section) => section.group)
const journal = (sections: ReturnType<typeof dayAlerts>) => sections.find((section) => section.group === 'journal')?.alerts ?? []

describe('day alerts', () => {
  it('orders the groups decision, plan problems, journal', () => {
    const sections = dayAlerts({ plan: plan(['A1', 'R1', 'R2'], 2), scenario, review: urgent, events: [simEvent(urgent, 'running'), simEvent(delay, 'done')] })
    expect(groups(sections)).toEqual(['decision', 'problems', 'journal'])
    expect(sections[0].alerts.map((alert) => alert.tone)).toEqual(['decision'])
    expect(sections[1].alerts.map((alert) => alert.tone)).toEqual(['bad', 'warn', 'warn'])
    expect(sections[1].alerts[0].target).toEqual({ kind: 'order', id: 'A1' })
  })

  it('leaves out empty groups', () => {
    expect(groups(dayAlerts({ plan: plan([]), scenario, review: null, events: [] }))).toEqual([])
  })

  it('does not write a moved count when the event has no result', () => {
    const [entry] = journal(dayAlerts({ plan: null, scenario, review: null, events: [simEvent(delay, 'done')] }))
    expect(entry.text).toBe('Иванов на 30 мин')
    expect(entry.text).not.toMatch(/Сдвинуто|изменени/)
    expect(entry.target).toEqual({ kind: 'engineer', id: 'E1' })
  })

  it('does not write that the plan is rebuilt for the event that waits for a decision', () => {
    const sections = dayAlerts({ plan: null, scenario, review: urgent, events: [simEvent(urgent, 'running')] })
    expect(journal(sections)).toEqual([])
    expect(JSON.stringify(sections)).not.toMatch(/Перестраиваем/)
  })

  it('writes one entry per event, newest first', () => {
    const events = [simEvent(delay, 'done'), simEvent(urgent, 'rejected', { summary: { moved: 0, frozen: 0, planId: 'p', seconds: 1, rejected: true } })]
    const entries = journal(dayAlerts({ plan: null, scenario, review: null, events }))
    expect(entries.map((entry) => entry.time)).toEqual(['14:07', '11:10'])
    expect(new Set(entries.map((entry) => entry.id)).size).toBe(2)
  })

  it('shows the same change count as the decision card for the applied plan', () => {
    const before = { routes: routes({ E1: [['A', '10:00'], ['B', '11:00']], E2: [] }) } as unknown as Plan
    const after = { routes: routes({ E1: [['B', '11:20']], E2: [['A', '10:00']] }) } as unknown as Plan
    const changes = planChanges(before, after)
    const [entry] = journal(dayAlerts({ plan: null, scenario, review: null, events: [simEvent(delay, 'done', { changes })] }))
    expect(changes.count).toBe(2)
    expect(entry.text).toBe('Иванов на 30 мин. 2 изменения')
  })

  it('names the placed order once in the journal entry of an applied emergency', () => {
    const changes = planChanges({ routes: routes({ E1: [['A', '10:00']] }) } as unknown as Plan, { routes: routes({ E1: [['A', '10:20']] }) } as unknown as Plan)
    const placed = 'SOS-100 → Иванов, начало 14:38'
    const [entry] = journal(dayAlerts({ plan: null, scenario, review: null, events: [simEvent(urgent, 'done', { changes, placed })] }))
    expect(entry.text).toBe('SOS-100 → Иванов, начало 14:38. 1 изменение')
  })
})

describe('radio arrow keys', () => {
  it('steps forward and back and wraps around', () => {
    expect(steppedIndex('ArrowDown', 0, 3)).toBe(1)
    expect(steppedIndex('ArrowUp', 0, 3)).toBe(2)
    expect(steppedIndex('ArrowRight', 2, 3)).toBe(0)
    expect(steppedIndex('Enter', 1, 3)).toBeNull()
  })
})
