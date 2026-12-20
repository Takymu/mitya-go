import { describe, expect, it } from 'vitest'

import { fixture } from '../src/data/fixture-transport'
import type { Translator } from '../src/i18n/i18n'
import { figureParts } from '../src/tree/PlanRow'
import {
  dateGroup,
  filterProjects,
  fromKernelTree,
  groupProjects,
  knownZoneFilter,
  splitPlans,
  type PlanSummary,
  type PlanStatus,
  type TreePlan,
  type TreeProject,
} from '../src/tree/project-tree'
import { DEFAULT_TREE_SETTINGS } from '../src/tree/tree-settings'

const WEDNESDAY = '2026-10-21'
const SUNDAY = '2026-10-25'

function plan(id: string, status: PlanStatus = 'draft', baseline = false): TreePlan {
  return { id, name: id, status, baseline, running: false, summary: null, engine: null, kind: 'plan' }
}

function project(id: string, date: string, zone: string | null = null, plans: TreePlan[] = []): TreeProject {
  return { id, title: id, date, zone, zoneTitle: zone, plans }
}

describe('date groups', () => {
  it('splits days at midnight', () => {
    expect(dateGroup('2026-10-21', WEDNESDAY)).toBe('today')
    expect(dateGroup('2026-10-22', WEDNESDAY)).toBe('tomorrow')
    expect(dateGroup('2026-10-20', WEDNESDAY)).toBe('week')
  })

  it('splits weeks on monday', () => {
    expect(dateGroup('2026-10-19', WEDNESDAY)).toBe('week')
    expect(dateGroup('2026-10-18', WEDNESDAY)).toBe('earlier')
    expect(dateGroup('2026-10-25', WEDNESDAY)).toBe('week')
    expect(dateGroup('2026-10-26', WEDNESDAY)).toBe('later')
  })

  it('keeps tomorrow ahead of the week boundary on sunday', () => {
    expect(dateGroup('2026-10-26', SUNDAY)).toBe('tomorrow')
    expect(dateGroup('2026-10-27', SUNDAY)).toBe('later')
  })

  it('puts an unreadable date into the earlier group', () => {
    expect(dateGroup('17.08.2026', WEDNESDAY)).toBe('earlier')
  })

  it('orders groups from today and the newest project first', () => {
    const projects = [project('old', '2026-08-17'), project('today', WEDNESDAY), project('older', '2026-08-01'), project('next', '2026-10-22')]

    const groups = groupProjects(projects, WEDNESDAY, true)

    expect(groups.map((group) => group.key)).toEqual(['today', 'tomorrow', 'earlier'])
    expect(groups[2].projects.map((item) => item.id)).toEqual(['old', 'older'])
  })

  it('gives one group without dates when grouping is off', () => {
    const groups = groupProjects([project('a', '2026-08-17'), project('b', WEDNESDAY)], WEDNESDAY, false)

    expect(groups).toEqual([{ key: 'all', projects: [project('b', WEDNESDAY), project('a', '2026-08-17')] }])
  })

  it('drops the group header when every project falls into one group', () => {
    const groups = groupProjects([project('a', '2026-08-17'), project('b', '2026-08-18')], WEDNESDAY, true)

    expect(groups).toEqual([{ key: 'all', projects: [project('b', '2026-08-18'), project('a', '2026-08-17')] }])
  })
})

describe('visible plans', () => {
  it('shows five of seven and keeps the selected and the baseline plan', () => {
    const plans = [plan('p1', 'draft', true), plan('p2', 'selected'), plan('p3'), plan('p4'), plan('p5'), plan('p6'), plan('p7')]

    const { shown, hidden } = splitPlans(plans, 5)

    expect(shown.map((item) => item.id)).toEqual(['p1', 'p2', 'p5', 'p6', 'p7'])
    expect(hidden.map((item) => item.id)).toEqual(['p3', 'p4'])
  })

  it('keeps an executing plan and a running calculation visible past the limit', () => {
    const running = { ...plan('run'), running: true }
    const plans = [plan('p1', 'executing'), plan('p2'), plan('p3'), running]

    const { shown, hidden } = splitPlans(plans, 2)

    expect(shown.map((item) => item.id)).toEqual(['p1', 'run'])
    expect(hidden).toHaveLength(2)
  })
})

describe('filters', () => {
  const projects = [
    project('east', '2026-08-17', 'east', [plan('e1', 'selected'), plan('e2')]),
    project('south', '2026-08-17', 'south', [plan('s1')]),
    project('east-today', WEDNESDAY, 'east', [plan('t1', 'done')]),
  ]

  it('keeps only the projects of the chosen zone', () => {
    const shown = filterProjects(projects, { zone: 'east', period: null, status: null }, WEDNESDAY)

    expect(shown.map((item) => item.id)).toEqual(['east', 'east-today'])
  })

  it('keeps only plans with the chosen status and drops projects without them', () => {
    const shown = filterProjects(projects, { zone: null, period: null, status: 'draft' }, WEDNESDAY)

    expect(shown.map((item) => [item.id, item.plans.map((entry) => entry.id)])).toEqual([
      ['east', ['e2']],
      ['south', ['s1']],
    ])
  })

  it('keeps only projects of the chosen period', () => {
    const shown = filterProjects(projects, { zone: null, period: 'today', status: null }, WEDNESDAY)

    expect(shown.map((item) => item.id)).toEqual(['east-today'])
  })

  it('ignores a stored zone that no project has any more', () => {
    const stale = { zone: 'gone', period: null, status: null }

    expect(knownZoneFilter(stale, projects).zone).toBeNull()
    expect(knownZoneFilter({ ...stale, zone: 'east' }, projects).zone).toBe('east')
  })
})

describe('row figures', () => {
  const t: Translator = (key, params) => `${String(key)}${params ? JSON.stringify(params) : ''}`
  const summary: PlanSummary = { emergencies: 2, emergencyTotal: 3, placed: 66, total: 66, engineers: 10, km: 172.4 }

  it('puts emergencies first, then jobs, engineers and km', () => {
    const parts = figureParts(t, summary, 66)

    expect(parts.map((part) => part.text.split('{')[0])).toEqual(['ui.tree.plan.figure.emergencies', 'ui.tree.plan.figures', 'ui.tree.plan.figure.engineers', expect.stringContaining('172')])
  })

  it('flags missing emergencies and a job total that differs from the open plan', () => {
    const parts = figureParts(t, summary, 67)

    expect(parts.map((part) => part.warn)).toEqual([true, true, false, false])
    expect(figureParts(t, { ...summary, emergencies: 3 }, 66).some((part) => part.warn)).toBe(false)
  })

  it('shows nothing for a row without counts', () => {
    expect(figureParts(t, null, 66)).toEqual([])
  })
})

describe('kernel tree', () => {
  it('reads days, statuses and the lexicographic summary from the plan tree', () => {
    const projects = fromKernelTree(fixture('kernel.tree'))
    const demo = projects.find((item) => item.id === 'demo')

    expect(projects.map((item) => [item.id, item.zone])).toEqual([
      ['demo', 'Восток'],
      ['vostok-0818', 'Восток'],
      ['sandbox', null],
    ])
    expect(demo?.plans.map((item) => [item.id, item.status])).toEqual([
      ['p-0101', 'done'],
      ['p-0102', 'executing'],
    ])
    expect(demo?.plans[1].summary).toEqual({ emergencies: 1, emergencyTotal: null, placed: 10, total: null, engineers: 3, km: 69.61 })
    expect(demo?.plans[1].engine).toBe('engine-ortools 1.0.0')
    expect(demo?.plans[1].notes).toHaveLength(1)
  })

  it('recognizes a baseline engine plan for comparison', () => {
    const tree = fixture('kernel.tree')
    tree.folders[0].days[0].plans[0].plan.engine = 'engine-baseline@1.0.0'
    expect(fromKernelTree(tree)[0].plans[0].baseline).toBe(true)
  })

  it('marks only the recommended plan of a variants group', () => {
    const plans = fromKernelTree(fixture('kernel.tree')).flatMap((project) => project.plans)

    expect(plans.filter((item) => item.recommended).map((item) => item.id)).toEqual(['p-0201'])
  })

  it('names an unnamed plan by its creation time', () => {
    const tree = fixture('kernel.tree')
    const row = tree.folders[0].days[0].plans[0]
    row.plan.name = ''
    row.plan.planned_from = 432

    expect(fromKernelTree(tree)[0].plans[0].name).toBe('План 07:12')
  })

  it('distinguishes plans computed in the same minute', () => {
    const tree = fixture('kernel.tree')
    const day = tree.folders[0].days[0]
    const first = day.plans[0]
    const second = structuredClone(first)
    first.plan.name = ''
    first.plan.planned_from = 600
    second.plan.name = ''
    second.plan.planned_from = 600
    second.plan.id = 'p-0199'
    day.plans = [first, second]

    expect(fromKernelTree(tree)[0].plans.map((plan) => plan.name)).toEqual(['План 10:00', 'План 10:00 (2)'])
  })

  it('treats an unknown plan status as a draft', () => {
    const tree = fixture('kernel.tree')
    tree.folders[0].days[0].plans[0].plan.status = 'archived'

    expect(fromKernelTree(tree)[0].plans[0].status).toBe('draft')
  })
})

describe('tree settings', () => {
  it('shows five plans and folds the earlier group by default', () => {
    expect(DEFAULT_TREE_SETTINGS.visiblePlans).toBe(5)
    expect(DEFAULT_TREE_SETTINGS.collapsed).toEqual(['earlier'])
  })
})
