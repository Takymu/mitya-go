// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import App from '../src/App'
import { api } from '../src/api'
import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { DataContext } from '../src/data/hooks'
import { kernelDisplay } from '../src/data/kernel-display'
import { createDataStore } from '../src/data/store'
import { useEditor } from '../src/shell/editor-context'
import { ProjectTree } from '../src/tree/ProjectTree'
import { useProjects } from '../src/tree/useProjects'
import type { PlanResponse } from '../src/types'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

vi.mock('../src/shell/EditorShell', () => ({
  EditorShell: () => {
    const editor = useEditor()
    const tree = useProjects()
    return <>
      <output>{JSON.stringify({ workspace: editor.workspace, planId: editor.plan?.id, routes: editor.plan?.routes, listed: tree.projects.flatMap((project) => project.plans.map((plan) => plan.id)) })}</output>
      <ProjectTree renaming={null} onRenamed={() => undefined} />
    </>
  },
}))

let host: HTMLElement
let root: Root

function response(): PlanResponse {
  const { plan, scenario } = kernelDisplay(fixture('kernel.plan'), null)!
  return {
    optimized: { ...plan, id: 'source', scenario_id: 'demo' },
    baseline: { ...plan, id: 'source-base', scenario_id: 'demo', kind: 'baseline', routes: plan.routes.slice(0, 1) },
    scenario: { ...scenario, id: 'demo' }, variants: [], comparison: [], diff: null,
    control: { available: false, summary: '', brigades: 0, covered_orders: 0, late_starts: 0, rows: [] },
  }
}

beforeEach(() => {
  localStorage.clear()
  window.history.replaceState(null, '', '/?day=demo')
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }))
  const value = response()
  vi.spyOn(api, 'scenarios').mockResolvedValue([{ id: 'demo', name: 'Восток', date: '2026-10-20', office: 'east', orders: 1, engineers: 1 }] as never)
  vi.spyOn(api, 'scenario').mockResolvedValue(value.scenario)
  vi.spyOn(api, 'currentPlan').mockResolvedValue(value)
  vi.spyOn(api, 'getPlan').mockImplementation(async (id) => id === value.baseline.id ? { ...value, optimized: value.baseline } : value)
  vi.spyOn(api, 'materializeBaseline').mockResolvedValue({ ...value, optimized: value.baseline })
  vi.spyOn(api, 'savedPlans').mockResolvedValue([])
  vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, status: 404, json: async () => ({ detail: 'not found' }) })))
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
})

afterEach(() => {
  act(() => { root.unmount() })
  host.remove()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('baseline tree opening', () => {
  it('shows the persisted baseline on a clean kernel day without a current or optimized plan', async () => {
    const tree = fixture('kernel.tree')
    const day = tree.folders[0].days[0]
    day.plans = [{ ...day.plans[0], plan: { ...day.plans[0].plan, id: 'p-base', name: 'Базовый', engine: 'engine-baseline@1.0.0', status: 'draft' } }]
    tree.folders = [{ ...tree.folders[0], days: [day] }]
    vi.mocked(api.currentPlan).mockResolvedValue(null)
    const transport = fixtureTransport({ query: async (name, args) => name === 'kernel.tree' ? tree as never : fixtureTransport().query(name, args) })

    await act(async () => { root.render(<DataContext.Provider value={createDataStore(transport)}><App /></DataContext.Provider>) })

    expect([...host.querySelectorAll('.tr-plan-name')].map((row) => row.textContent)).toEqual(['Базовый'])
    expect(host.querySelector('.tr-plan-group')?.textContent).toContain('План на день не принят')
    expect(api.materializeBaseline).not.toHaveBeenCalled()
    expect(api.getPlan).not.toHaveBeenCalled()
  })

  it('does not inject a virtual legacy baseline as an openable plan', async () => {
    window.history.replaceState(null, '', '/')
    const transport = fixtureTransport({ query: async (name, args) => name === 'kernel.tree' ? { folders: [] } as never : fixtureTransport().query(name, args) })
    await act(async () => { root.render(<DataContext.Provider value={createDataStore(transport)}><App /></DataContext.Provider>) })
    for (let count = 0; count < 5; count += 1) {
      await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)) })
    }
    const state = JSON.parse(host.querySelector('output')!.textContent!)
    expect(state.planId).toBe('source')
    expect(state.listed).toEqual(['source'])
    expect(host.querySelectorAll('.tr-plan-name')).toHaveLength(1)
    expect(api.getPlan).not.toHaveBeenCalled()
    expect(api.materializeBaseline).not.toHaveBeenCalled()
  })
})
