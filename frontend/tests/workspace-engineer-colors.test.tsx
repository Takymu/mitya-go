// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { colorResolver, type ColorMode } from '../src/colors'
import type { Scenario } from '../src/types'
import { useWorkspaceView } from '../src/useWorkspaceView'

vi.mock('../src/components/Simulation', () => ({ useSimulationView: () => ({}) }))
vi.mock('../src/useRoadLegs', () => ({ useRoadLegs: () => null }))
vi.mock('../src/plan-session', () => ({ currentKpi: () => null }))

type Input = Parameters<typeof useWorkspaceView>[0]

const day = {
  office: { address: 'Офис', lat: 55.7, lon: 37.6 },
  engineers: ['E-03', 'E-01', 'E-02'].map((id) => ({
    id,
    transport: 'car',
    start: { address: 'Офис', lat: 55.7, lon: 37.6 },
  })),
} as Scenario

let root: Root
let host: HTMLDivElement
let input: Input
let colorOf: (id: string) => string

function Probe() {
  colorOf = useWorkspaceView(input).colorOf
  return null
}

async function render() {
  await act(async () => root.render(<Probe />))
}

function selectPlan(ids: string[]) {
  input.display = {
    plan: { id: ids.join(',') },
    scenario: { ...day, engineers: day.engineers.filter((engineer) => ids.includes(engineer.id)) },
    geometry: {},
  } as Input['display']
}

beforeEach(() => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  input = {
    state: { preview: null, plan: null, scenario: null },
    scenarioId: 'day',
    params: {},
    tab: 'map',
    mapMode: 'plan',
    map: { colorMode: 'engineer', candidate: null, engineerFilter: { skills: [], transports: [] } },
    previews: {},
    live: {},
    job: null,
    review: null,
    reviewPlan: null,
    roadsFor: () => null,
    last: null,
    sim: { busy: false, clock: 480 },
    simTouched: false,
    editing: false,
    display: null,
    dayScenario: day,
  } as unknown as Input
})

afterEach(async () => {
  await act(async () => root.unmount())
  host.remove()
})

describe('workspace engineer colors', () => {
  it('keeps the day palette without a plan and across selected plan subsets', async () => {
    await render()
    const ids = day.engineers.map((engineer) => engineer.id)
    const colors = ids.map(colorOf)
    expect(colors).toEqual(ids.map(colorResolver('engineer', day)))

    selectPlan(['E-02', 'E-03'])
    await render()
    expect(ids.map(colorOf)).toEqual(colors)

    selectPlan(['E-03'])
    await render()
    expect(ids.map(colorOf)).toEqual(colors)

    input.display = null
    await render()
    expect(ids.map(colorOf)).toEqual(colors)
  })

  it.each(['scenario', 'preview'] as const)('uses the legacy day %s before a displayed subset', async (source) => {
    input.dayScenario = null
    input.state[source] = day
    selectPlan(['E-03'])
    await render()

    expect(colorOf('E-03')).toBe(colorResolver('engineer', day)('E-03'))
  })

  it.each(['office', 'transport'] as ColorMode[])('keeps %s colors based on the displayed scenario', async (mode) => {
    input.map.colorMode = mode
    selectPlan(['E-03'])
    input.display!.scenario.engineers[0] = {
      ...input.display!.scenario.engineers[0],
      transport: 'foot',
      start: { address: 'Другой офис', lat: 55.8, lon: 37.7 },
    }
    await render()

    expect(colorOf('E-03')).toBe(colorResolver(mode, input.display!.scenario)('E-03'))
  })
})
