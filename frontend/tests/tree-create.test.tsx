// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { ContextChip } from '../src/shell/ContextChip'
import { DEFAULT_PARAMS } from '../src/components/PlanControl'
import { registerCommand } from '../src/commands/registry'
import type { PlanView } from '../src/kernel/types'
import { EditorContext, type EditorContextValue } from '../src/shell/editor-context'
import { ProjectTree } from '../src/tree/ProjectTree'
import { LeftPanel } from '../src/tree/LeftPanel'
import { setFolderPreset } from '../src/tree/folders'
import type { TreePlan, TreeProject } from '../src/tree/project-tree'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const mocks = vi.hoisted(() => ({ projects: [] as TreeProject[], refresh: vi.fn(), currentId: 'east', fromKernel: true, baseline: null as TreePlan | null, loaded: { state: 'loading', data: null as PlanView | null } }))
vi.mock('../src/data/hooks', async (original) => ({ ...await original<typeof import('../src/data/hooks')>(), useKernelPlan: () => mocks.loaded }))
vi.mock('../src/tree/useProjects', () => ({
  useProjects: () => ({ projects: mocks.projects, currentId: mocks.currentId, currentPlanId: null, today: '2026-10-20', fromKernel: mocks.fromKernel, refreshSaved: mocks.refresh, hover: vi.fn() }),
  useCurrentFolderId: () => 'zone:east',
  useBaselinePlan: (_id: string | null, enabled: boolean) => enabled ? mocks.baseline : null,
  isComparable: () => false,
}))

let host: HTMLElement
let root: Root
let editor: EditorContextValue

beforeEach(() => {
  localStorage.clear()
  mocks.currentId = 'east'
  mocks.fromKernel = true
  mocks.baseline = null
  mocks.loaded = { state: 'loading', data: null }
  mocks.projects = [
    { id: 'east', title: 'Восточный день', date: '2026-10-20', zone: 'east', zoneTitle: 'Восток', plans: [] },
    { id: 'east-next', title: 'Следующий день', date: '2026-10-21', zone: 'east', zoneTitle: 'Восток', plans: [] },
  ]
  editor = {
    dayId: 'east', days: [{ id: 'east', name: 'Восточный день', date: '2026-10-20' }], busy: false,
    setDay: vi.fn(), actions: { planDay: vi.fn(), cancelRun: vi.fn() }, dialogs: { openDialog: vi.fn() }, sim: { playing: false }, uploading: null, review: null,
    kernelDay: false, kernelDayId: null, kernelPlanId: null, preview: { id: 'east' }, scenario: null,
  } as unknown as EditorContextValue
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
})

it('finds the legacy baseline by name without adding it to unrelated results', async () => {
  mocks.fromKernel = false
  mocks.baseline = { id: 'base', name: 'Базовый план', status: 'draft', baseline: true, running: false, summary: null, engine: null, kind: 'plan' }
  mocks.projects[0].plans = [{ ...mocks.baseline, id: 'ordinary', name: 'Обычный маршрут', baseline: false }]
  const draw = (query: string) => act(() => root.render(<EditorContext.Provider value={editor}><ProjectTree renaming={null} onRenamed={() => undefined} query={query} /></EditorContext.Provider>))
  draw('Базовый')
  expect([...host.querySelectorAll('.tr-plan-name')].map((item) => item.textContent)).toEqual(['Базовый план'])
  draw('Обычный')
  expect([...host.querySelectorAll('.tr-plan-name')].map((item) => item.textContent)).toEqual(['Обычный маршрут'])
})

it('uses compact project/settings actions, creates with the saved preset, and opens settings before planning', async () => {
  const imported = vi.fn()
  const unregister = registerCommand({ id: 'file.new', title: 'Новый проект', run: imported })
  const preset = { params: { ...DEFAULT_PARAMS, timeLimit: 12 }, variant: { plugins: ['lunch-break'], settings: { kernel: { seed: 17 } } } }
  setFolderPreset('zone:east', preset)
  await act(async () => root.render(<EditorContext.Provider value={editor}><LeftPanel /></EditorContext.Provider>))
  expect(host.querySelector('.primary.tr-plan-new')).toBeNull()
  act(() => host.querySelector<HTMLButtonElement>('.tr-project-new')!.click())
  expect(imported).toHaveBeenCalledOnce()
  unregister()
  act(() => host.querySelector<HTMLButtonElement>('.tr-plan-settings')!.click())
  expect(editor.dialogs.openDialog).toHaveBeenCalledWith('plan-settings', { folder: 'zone:east' })
  expect(editor.actions.planDay).not.toHaveBeenCalled()
  expect(host.querySelectorAll('.tr-day-create')).toHaveLength(2)
  act(() => host.querySelector<HTMLButtonElement>('.tr-day-create')!.click())
  expect(editor.actions.planDay).toHaveBeenCalledWith(preset)
  vi.mocked(editor.actions.planDay).mockClear()
  act(() => host.querySelector('.tr-project > .tr-row')!.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true })))
  const settings = [...document.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')].find((item) => item.textContent === 'Создать план с настройками')!
  act(() => settings.click())
  expect(editor.actions.planDay).not.toHaveBeenCalled()
  expect(editor.dialogs.openDialog).toHaveBeenLastCalledWith('plan-settings', { folder: 'zone:east' })
})

it('waits for the requested inactive kernel day to load before creating its plan', async () => {
  editor = { ...editor, kernelDay: true, kernelDayId: 'east' }
  const original = editor.actions.planDay
  editor.setDay = vi.fn((id: string) => {
    editor = { ...editor, dayId: id, kernelDayId: id }
    mocks.currentId = id
    root.render(<EditorContext.Provider value={editor}><ContextChip /><ProjectTree renaming={null} onRenamed={() => undefined} /></EditorContext.Provider>)
  })
  await render()
  act(() => host.querySelectorAll<HTMLButtonElement>('.tr-day-create')[1].click())
  expect(editor.setDay).toHaveBeenCalledWith('east-next')
  expect(original).not.toHaveBeenCalled()
  mocks.loaded = { state: 'ready', data: { day: { id: 'east' } } as PlanView }
  await render()
  expect(original).not.toHaveBeenCalled()
  mocks.loaded = { state: 'ready', data: { day: { id: 'east-next' } } as PlanView }
  await render()
  expect(original).toHaveBeenCalledOnce()
})

it('keeps pending progress and cancellation under a collapsed day and removes it when the run ends', async () => {
  mocks.projects[0].plans = [{ id: 'running', name: 'Новый план', status: 'draft', baseline: false, running: true, progress: 0.4, summary: null, engine: null, kind: 'plan' }]
  editor = { ...editor, busy: true }
  await render()
  act(() => host.querySelector<HTMLButtonElement>('.tr-day-toggle')!.click())
  expect(host.querySelector('.tr-day-toggle')?.getAttribute('aria-expanded')).toBe('false')
  expect(host.querySelector('.tr-pending progress')?.getAttribute('value')).toBe('0.4')
  expect(host.querySelector('.tr-pending')?.textContent).toContain('40 %')
  expect(host.querySelector('.tr-plan.is-running')).toBeNull()
  expect(host.querySelector<HTMLButtonElement>('.tr-day-create')?.disabled).toBe(true)
  act(() => host.querySelector<HTMLButtonElement>('.tr-pending button')!.click())
  expect(editor.actions.cancelRun).toHaveBeenCalledOnce()
  mocks.projects[0].plans = []
  editor = { ...editor, busy: false }
  await render()
  expect(host.querySelector('.tr-pending')).toBeNull()
  expect(host.querySelector<HTMLButtonElement>('.tr-day-create')?.disabled).toBe(false)
})

afterEach(() => {
  act(() => root.unmount())
  host.remove()
})

async function render() {
  await act(async () => root.render(<EditorContext.Provider value={editor}><ContextChip /><ProjectTree renaming={null} onRenamed={() => undefined} /></EditorContext.Provider>))
}

it('opens the same day actions from the chip and the tree with keyboard focus restoration', async () => {
  await render()
  const chip = host.querySelector<HTMLButtonElement>('.sh-chip')!
  act(() => chip.click())
  const menu = document.querySelector<HTMLElement>('[role="menu"]')!
  const actions = [...menu.querySelectorAll('button')].map((item) => [item.textContent, item.disabled])
  expect(actions.map(([label]) => label)).toContain('Открыть день')
  expect(menu.contains(document.activeElement)).toBe(true)
  expect(menu.querySelector('[role="menuitemradio"]')).toBeNull()
  act(() => menu.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })))
  expect(document.querySelector('[role="menu"]')).toBeNull()
  expect(document.activeElement).toBe(chip)
  const row = host.querySelector('.tr-project > .tr-row')!
  act(() => row.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 40, clientY: 60 })))
  const treeMenu = document.querySelector<HTMLElement>('[role="menu"]')!
  expect([...treeMenu.querySelectorAll('button')].map((item) => [item.textContent, item.disabled])).toEqual(actions)
  const open = treeMenu.querySelector<HTMLButtonElement>('button')!
  act(() => open.click())
  expect(editor.setDay).toHaveBeenCalledWith('east')
  expect(document.querySelector('[role="menu"]')).toBeNull()
})

it('filters folder, day and plan names as typed, retains filters, and restores the tree after clearing', async () => {
  mocks.projects[0].plans = [{ id: 'p-east', name: 'Обычный маршрут', status: 'draft', baseline: false, running: false, summary: null, engine: null, kind: 'plan' }]
  mocks.projects[1].plans = [{ ...mocks.projects[0].plans[0], id: 'p-next', name: 'Срочный маршрут' }]
  await act(async () => root.render(<EditorContext.Provider value={editor}><LeftPanel /></EditorContext.Provider>))
  const search = host.querySelector<HTMLInputElement>('[name="project-search"]')!
  const type = (value: string) => act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(search, value)
    search.dispatchEvent(new Event('input', { bubbles: true }))
  })
  type('  СРОЧНЫЙ  ')
  expect([...host.querySelectorAll('.tr-project-open')].map((item) => item.textContent)).toHaveLength(1)
  expect(host.querySelector('.tr-plan-name')?.textContent).toBe('Срочный маршрут')
  expect(host.querySelector('.tr-day-toggle')?.getAttribute('aria-expanded')).toBe('true')
  type('Восточный день')
  expect(host.querySelector('.tr-project-open')?.getAttribute('title')).toBe('Восточный день')
  type('Восток')
  expect(host.querySelectorAll('.tr-project-open')).toHaveLength(2)
  type('неизвестный')
  expect(host.querySelectorAll('.tr-project-open')).toHaveLength(0)
  expect(host.querySelector('[role="status"]')?.textContent).toBe('Ничего не найдено')
  type('')
  expect(host.querySelectorAll('.tr-project-open')).toHaveLength(2)
  const filter = host.querySelector<HTMLButtonElement>('[aria-label="Фильтры"]')!
  act(() => filter.click())
  expect(filter.getAttribute('aria-expanded')).toBe('true')
  expect(host.querySelector('.tr-filters')).not.toBeNull()
})
