// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import App from '../src/App'
import { AnalysisView } from '../src/analysis/AnalysisView'
import { api } from '../src/api'
import { runCommand, useCommandList } from '../src/commands/registry'
import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { DataContext } from '../src/data/hooks'
import { kernelDisplay } from '../src/data/kernel-display'
import { createDataStore } from '../src/data/store'
import { setLang } from '../src/i18n/i18n'
import { useEditor, type EditorContextValue } from '../src/shell/editor-context'
import { WorkspaceSwitcher } from '../src/shell/WorkspaceSwitcher'
import { ProjectTree } from '../src/tree/ProjectTree'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let editor: EditorContextValue
vi.mock('../src/shell/EditorShell', () => ({
  EditorShell: () => {
    editor = useEditor()
    const commands = useCommandList()
    return <>
      <output>{commands.find((command) => command.id === 'file.close-plan')?.title}</output>
      <WorkspaceSwitcher />
      <ProjectTree renaming={null} onRenamed={() => undefined} />
      {editor.workspace === 'analysis' && <AnalysisView />}
    </>
  },
}))

let host: HTMLElement
let root: Root

beforeEach(() => {
  localStorage.clear()
  setLang('ru')
  window.history.replaceState(null, '', '/?day=demo&plan=p-0102')
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }))
  const { plan, scenario } = kernelDisplay(fixture('kernel.plan'), null)!
  vi.spyOn(api, 'scenarios').mockResolvedValue([{ id: 'demo', name: 'Восток', date: '2026-10-20', office: 'east', orders: 1, engineers: 1 }] as never)
  vi.spyOn(api, 'scenario').mockResolvedValue(scenario)
  vi.spyOn(api, 'currentPlan').mockResolvedValue({ optimized: plan, scenario, variants: [] } as never)
  vi.spyOn(api, 'savedPlans').mockResolvedValue([])
  vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, status: 404, json: async () => ({ detail: 'not found' }) })))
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

async function render(kernelDay = true, pendingPaths = false) {
  const transport = fixtureTransport({ query: async (name, args) => {
    if (name === 'kernel.paths' && pendingPaths) {
      return new Promise(() => undefined)
    }
    return name === 'kernel.tree' && !kernelDay ? { folders: [] } as never : fixtureTransport().query(name, args)
  } })
  await act(async () => root.render(<DataContext.Provider value={createDataStore(transport)}><App /></DataContext.Provider>))
}

function expectClosed() {
  expect(editor.activePlanId).toBeNull()
  expect(editor.plan).toBeNull()
  expect(editor.view.workspacePlan).toBeNull()
  expect(editor.view.shownRoutes).toBeNull()
  expect(editor.scenario?.orders.length).toBeGreaterThan(0)
  expect(window.location.search).toBe('?day=demo')
}

it('closes through the command and leaves the day and its plans open after reload', async () => {
  await render()
  expect(editor.plan?.id).toBe('p-0102')
  expect(host.querySelector('output')?.textContent).toBe('Закрыть план')
  const plans = host.querySelectorAll('.tr-plan-name').length

  await act(async () => { expect(runCommand('file.close-plan')).toBe(true) })

  expectClosed()
  expect(host.querySelectorAll('.tr-plan-name')).toHaveLength(plans)
  expect([...host.querySelectorAll<HTMLButtonElement>('.sh-ws')].slice(0, 2).every((button) => !button.disabled)).toBe(true)
  expect(runCommand('file.close-plan')).toBe(false)
  await act(async () => root.unmount())
  root = createRoot(host)
  await render()
  expectClosed()
  expect(api.currentPlan).not.toHaveBeenCalled()
})

it('closes on a second click on the open tree row and can reopen it', async () => {
  await render()
  const row = () => host.querySelector<HTMLButtonElement>('#tr-plan-open-p-0102')!
  await act(async () => row().click())
  expectClosed()

  await act(async () => row().click())
  expect(editor.plan?.id).toBe('p-0102')
})

it('closes from the selected plan context menu', async () => {
  await render()
  await act(async () => host.querySelector('#tr-plan-open-p-0102')!.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true })))
  const close = [...document.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')].find((button) => button.textContent === 'Закрыть план')!
  expect(close).toBeDefined()
  await act(async () => close.click())
  expectClosed()
})

it('uses Ctrl+W and preserves the independent analysis pair and workspace', async () => {
  await render()
  await act(async () => editor.actions.compare('p-0101', 'p-0102'))
  const key = new KeyboardEvent('keydown', { code: 'KeyW', key: 'w', ctrlKey: true, cancelable: true })
  await act(async () => window.dispatchEvent(key))

  expect(key.defaultPrevented).toBe(true)
  expectClosed()
  expect(editor.analysisPair).toEqual({ a: 'p-0101', b: 'p-0102' })
  expect(editor.workspace).toBe('analysis')
  expect(host.querySelector<HTMLButtonElement>('.sh-ws[aria-current="page"]')?.disabled).toBe(false)
})

it('returns to planning after reloading Analysis without a persisted pair and keeps Day reachable', async () => {
  await render()
  await act(async () => editor.actions.compare('p-0101', 'p-0102'))
  await act(async () => editor.actions.closePlan())
  expect(editor.workspace).toBe('analysis')
  await act(async () => root.unmount())
  root = createRoot(host)

  await render()

  expectClosed()
  expect(editor.analysisPair).toEqual({ a: null, b: null })
  expect(editor.workspace).toBe('planning')
  expect(host.querySelectorAll<HTMLButtonElement>('.sh-ws')[1].disabled).toBe(false)
  await act(async () => host.querySelectorAll<HTMLButtonElement>('.sh-ws')[1].click())
  expect(editor.workspace).toBe('day')
})

it('does not restore a legacy current plan from an explicit day URL', async () => {
  window.history.replaceState(null, '', '/?day=demo')
  await render(false)

  expect(editor.plan).toBeNull()
  expect(api.currentPlan).not.toHaveBeenCalled()
})

it('renders the actual Analysis picker and comparison after closing while map paths are still pending', async () => {
  await render(true, true)
  await act(async () => editor.actions.closePlan())
  await act(async () => editor.setWorkspace('day'))
  await act(async () => editor.setWorkspace('analysis'))

  expect(editor.plan).toBeNull()
  expect(host.querySelector('.an-picker')).not.toBeNull()
  expect(host.querySelector('.an-verdict')).not.toBeNull()
})
