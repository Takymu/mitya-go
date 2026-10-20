// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import App from '../src/App'
import { AnalysisView } from '../src/analysis/AnalysisView'
import { api } from '../src/api'
import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { DataContext } from '../src/data/hooks'
import { kernelDisplay } from '../src/data/kernel-display'
import { createDataStore } from '../src/data/store'
import { useEditor, type EditorContextValue } from '../src/shell/editor-context'
import type { SavedPlan } from '../src/types'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

let editor: EditorContextValue
vi.mock('../src/shell/EditorShell', () => ({
  EditorShell: () => {
    editor = useEditor()
    return editor.workspace === 'analysis' ? <AnalysisView /> : null
  },
}))

let root: Root
let host: HTMLDivElement

beforeEach(() => {
  localStorage.clear()
  window.history.replaceState(null, '', '/')
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }))
  vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, status: 404, json: async () => ({ detail: 'not found' }) })))
  const { plan, scenario } = kernelDisplay(fixture('kernel.plan'), null)!
  vi.spyOn(api, 'scenarios').mockResolvedValue([{ id: 'demo', name: 'Восток', orders: 1, engineers: 1 }, { id: 'other', name: 'Другой день', orders: 1, engineers: 1 }] as never)
  vi.spyOn(api, 'scenario').mockImplementation(async (id) => ({ ...scenario, id }))
  vi.spyOn(api, 'currentPlan').mockResolvedValue({ optimized: plan, baseline: null, scenario, variants: [] } as never)
  vi.spyOn(api, 'getPlan').mockResolvedValue({ optimized: plan, baseline: null, scenario, variants: [] } as never)
  vi.spyOn(api, 'previewSaved').mockResolvedValue({ optimized: plan, baseline: null, scenario, variants: [] } as never)
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
})

afterEach(() => {
  act(() => root.unmount())
  host.remove()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

it('keeps a pending saved-plan request across simulation clock renders and reloads for another day', async () => {
  let finish!: (items: SavedPlan[]) => void
  const savedPlans = vi.spyOn(api, 'savedPlans').mockImplementation(() => new Promise((resolve) => { finish = resolve }))
  const store = createDataStore(fixtureTransport({ query: async (name, args) => name === 'kernel.tree' ? { folders: [] } as never : fixtureTransport().query(name, args) }))
  await act(async () => root.render(<DataContext.Provider value={store}><App /></DataContext.Provider>))
  await act(async () => editor.setWorkspace('analysis'))
  const requests = savedPlans.mock.calls.length
  expect(requests).toBeGreaterThan(0)
  const complete = finish
  const initialClock = editor.sim.clock

  for (const minute of [1, 2, 3]) {
    await act(async () => editor.sim.setClock(initialClock + minute))
  }

  expect(savedPlans).toHaveBeenCalledTimes(requests)
  await act(async () => complete([{ id: 'saved-one', name: 'Сохранённый план', scenario_id: 'demo', saved_at: '', from_title: null, metrics: editor.plan!.metrics }]))
  await act(async () => host.querySelector<HTMLButtonElement>('[role=combobox]')!.click())
  expect(host.textContent).toContain('Сохранённый план')

  await act(async () => editor.setDay('other'))
  await act(async () => editor.setWorkspace('analysis'))
  expect(savedPlans).toHaveBeenLastCalledWith('other')
  expect(savedPlans).toHaveBeenCalledTimes(requests + 1)
})
