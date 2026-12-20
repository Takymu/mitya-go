// @vitest-environment jsdom
import { act, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import type { Plan, PlanEvent, Scenario } from '../types'
import { DayBar } from './DayBar'
import { RealDayEmergency } from './DayPanel'
import { useTools } from '../tools/registry'

const state = vi.hoisted(() => ({
  mode: 'simulation' as 'simulation' | 'execution',
  editor: null as Record<string, unknown> | null,
  real: null as Record<string, unknown> | null,
}))

vi.mock('../shell/editor-context', () => ({ useEditor: () => state.editor }))
vi.mock('./use-real-day', () => ({ useRealDay: () => state.real }))
vi.mock('../data/hooks', async (original) => ({
  ...(await original<typeof import('../data/hooks')>()),
  useDayView: () => ({ state: 'ready', data: { plan: {} } }),
  useCompare: () => ({ data: null }),
  useKernelPlan: () => ({ data: null }),
  useKernelPaths: () => ({ data: null }),
}))
vi.mock('./day-mode', () => ({
  useDayMode: () => state.mode,
  setDayMode: vi.fn(),
  missingFieldRequirement: () => null,
}))
vi.mock('./GpsImitation', () => ({ GpsImitation: () => null, FIELD_SIM: 'field-sim' }))
vi.mock('../components/Simulation', () => ({ SimulationBar: () => null }))
vi.mock('../api', () => ({
  api: {
    workTypes: async () => [
      { work_type: 'Аварийный выезд', skill: 'emergency', duration_min: 60, priority: 'urgent', priority_tier: 1, normative: '' },
    ],
  },
}))

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

const PLAN = { routes: [], unassigned: [], metrics: {} } as unknown as Plan
const SCENARIO = {
  id: 's1',
  orders: [{ id: 'o1', address: 'Ленина, 1', district: 'Центр', lat: 55.7, lon: 37.6 }],
  engineers: [{ id: 'e1', name: 'Иванов' }],
} as unknown as Scenario

let root: Root | null = null
let host: HTMLDivElement

afterEach(() => {
  act(() => root?.unmount())
  host.remove()
  vi.clearAllMocks()
})

function mount(children: ReactNode) {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  act(() => root!.render(children))
}

function editor(overrides: Record<string, unknown> = {}) {
  const sim = { busy: false, playing: false, resumeIn: null, clock: 600, toggle: vi.fn(), setClock: vi.fn() }
  return {
    sim,
    view: {
      simView: { form: null, picked: null, states: [], setForm: vi.fn(), setPicked: vi.fn() },
      workspacePlan: PLAN,
      workspaceScenario: SCENARIO,
    },
    review: null,
    actions: { planDay: vi.fn() },
    kernel: {
      state: 'on',
      plugins: [
        { enabled: true, manifest: { id: 'field-sim' } },
        { enabled: true, manifest: { id: 'engineer-link' } },
      ],
    },
    kernelDay: true,
    kernelDayId: 'd1',
    setWorkspace: vi.fn(),
    dialogs: { openDialog: vi.fn() },
    scenario: { engineers: [], orders: [] },
    selectEngineer: vi.fn(),
    panels: { left: { open: true }, right: { open: true }, toggle: vi.fn() },
    workspace: 'day',
    applyEvent: vi.fn(async (_event: PlanEvent) => ({})),
    ...overrides,
  }
}

const REAL_IDLE = { active: false, state: 'off', day: null, field: null, error: null }
const REAL_READY = { active: true, state: 'ready', day: { clock_s: 42_300 }, field: { engineers: {} }, error: null }

function Probe() {
  const tools = useTools('day')
  return <span data-testid="tools">{tools.map((tool) => tool.id).join(' ')}</span>
}

it('registers the emergency tool in the simulation and the real day', () => {
  for (const mode of ['simulation', 'execution'] as const) {
    state.mode = mode
    state.editor = editor()
    state.real = mode === 'execution' ? REAL_READY : REAL_IDLE
    mount(<><DayBar /><Probe /></>)
    expect(host.querySelector('[data-testid="tools"]')?.textContent).toContain('emergency')
    act(() => root?.unmount())
    root = null
    host.remove()
  }
})

it('submits a real day emergency at the day clock', async () => {
  state.mode = 'execution'
  state.real = REAL_READY
  const applyEvent = vi.fn(async (_event: PlanEvent) => ({}))
  const base = editor({ applyEvent })
  const view = base.view as unknown as Record<string, Record<string, unknown>>
  view.simView.form = 'urgent_order'
  view.simView.picked = [55.7, 37.6]
  state.editor = base

  mount(<RealDayEmergency />)
  await act(async () => undefined)
  act(() => host.querySelector<HTMLButtonElement>('.ev-form-actions .primary')!.click())
  await act(async () => undefined)

  expect(applyEvent).toHaveBeenCalledTimes(1)
  expect(applyEvent.mock.calls[0][0]).toMatchObject({ type: 'urgent_order', time: '11:45' })
})
