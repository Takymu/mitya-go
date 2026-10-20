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
import { useBaselinePlan, useProjects } from '../src/tree/useProjects'
import type { PlanResponse } from '../src/types'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

vi.mock('../src/shell/EditorShell', () => ({
  EditorShell: () => {
    const editor = useEditor()
    const tree = useProjects()
    const baseline = useBaselinePlan(tree.currentPlanId, true)
    return <>
      <button disabled={baseline === null} onClick={() => baseline !== null && tree.open(baseline)}>Базовый план</button>
      <output>{JSON.stringify({ workspace: editor.workspace, planId: editor.plan?.id, routes: editor.plan?.routes, listed: tree.projects.flatMap((project) => project.plans.map((plan) => plan.id)) })}</output>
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
  it('selects the legacy baseline routes in the current workspace and preserves its tree identity', async () => {
    const transport = fixtureTransport({ query: async (name, args) => name === 'kernel.tree' ? { folders: [] } as never : fixtureTransport().query(name, args) })
    await act(async () => { root.render(<DataContext.Provider value={createDataStore(transport)}><App /></DataContext.Provider>) })
    for (let count = 0; count < 5; count += 1) {
      await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)) })
    }
    const before = JSON.parse(host.querySelector('output')!.textContent!)
    expect(before.planId).toBe('source')
    await act(async () => { host.querySelector<HTMLButtonElement>('button')!.click() })
    const after = JSON.parse(host.querySelector('output')!.textContent!)
    expect(after.workspace).toBe(before.workspace)
    expect(after.planId).toBe('source-base')
    expect(after.routes).toEqual(response().baseline.routes)
    expect(after.listed).not.toContain('source-base')
    expect(host.querySelector<HTMLButtonElement>('button')!.disabled).toBe(false)
    expect(api.getPlan).toHaveBeenLastCalledWith('source-base')
    expect(api.materializeBaseline).toHaveBeenCalledWith('source')
  })
})
