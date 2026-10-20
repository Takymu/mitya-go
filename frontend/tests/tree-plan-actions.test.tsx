// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { api } from '../src/api'
import * as projectFiles from '../src/file/project-files'
import { DataContext } from '../src/data/hooks'
import { createDataStore } from '../src/data/store'
import { fixtureTransport } from '../src/data/fixture-transport'
import { I18nProvider } from '../src/i18n/I18nProvider'
import { PlanActions } from '../src/tree/PlanActions'
import type { TreePlan } from '../src/tree/project-tree'
import type { Projects } from '../src/tree/useProjects'

const editor = vi.hoisted(() => ({ busy: false, review: null, actions: { compare: vi.fn(), openPlan: vi.fn() }, setAnalysisPair: vi.fn(), setWorkspace: vi.fn(), setDay: vi.fn() }))
vi.mock('../src/shell/editor-context', () => ({ useEditor: () => editor }))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
let root: Root
let host: HTMLDivElement
const plan: TreePlan = { id: 'p-0101', name: 'Первый план', status: 'draft', baseline: false, running: false, summary: null, engine: null, kind: 'plan' }
const baseline = { ...plan, id: 'base', baseline: true }
const data: Projects = { projects: [], currentId: 'demo', currentPlanId: 'current', today: '2026-10-20', fromKernel: true, kernelDays: new Set(['demo']), open: vi.fn(), hover: vi.fn(), refreshSaved: vi.fn(), recent: [] }

beforeEach(() => {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', { configurable: true, value() { this.open = true } })
})
afterEach(() => {
  act(() => root.unmount())
  host.remove()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  vi.clearAllMocks()
})

async function mount(target = plan, kernel = true) {
  const transport = fixtureTransport()
  const command = vi.spyOn(transport, 'command')
  await act(async () => root.render(<I18nProvider><DataContext.Provider value={createDataStore(transport)}><ul><PlanActions plan={target} baseline={baseline} accepted={{ ...plan, id: data.currentPlanId!, status: 'selected' }} data={{ ...data, fromKernel: kernel, kernelDays: kernel ? data.kernelDays : new Set() }} dayId={data.currentId}><button>Первый план</button></PlanActions></ul></DataContext.Provider></I18nProvider>))
  return command
}
function menuItem(name: string) {
  const item = [...document.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')].find((item) => item.textContent === name)
  if (!item) {
    throw new Error(`No menu item ${name}`)
  }
  return item
}
async function context() {
  await act(async () => host.querySelector('li')!.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, clientX: 30, clientY: 40 })))
}

it('opens plan actions from the keyboard and compares the target with the baseline', async () => {
  await mount()
  const trigger = host.querySelector('button')!
  trigger.focus()
  await act(async () => trigger.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, key: 'F10', shiftKey: true })))
  expect(document.querySelector('[role="menu"]')).not.toBeNull()
  await act(async () => menuItem('Сравнить с базовым').click())
  expect(editor.actions.compare).toHaveBeenCalledWith(baseline.id, plan.id, data.currentId)
  expect(document.querySelector('[role="menu"]')).toBeNull()
})

it('saves the clicked plan and requires confirmation before deleting it', async () => {
  const command = await mount()
  await context()
  await act(async () => menuItem('Сохранить копию').click())
  const input = document.querySelector<HTMLInputElement>('dialog input')!
  expect(input.value).toBe(plan.name)
  await act(async () => document.querySelector('dialog form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })))
  expect(command).toHaveBeenCalledWith(expect.objectContaining({ name: 'kernel.save', plan_id: plan.id, args: { name: plan.name } }))
  await context()
  await act(async () => menuItem('Удалить').click())
  expect(command).not.toHaveBeenCalledWith(expect.objectContaining({ name: 'kernel.delete' }))
  expect(document.querySelector('dialog')?.textContent).toContain('Удалить план')
  await act(async () => document.querySelector('dialog form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })))
  expect(command).toHaveBeenCalledWith(expect.objectContaining({ name: 'kernel.delete', plan_id: plan.id }))
})

it('renames a legacy generated plan and reloads the open plan without selecting the renamed row', async () => {
  const rename = vi.spyOn(api, 'renamePlan').mockResolvedValue({} as never)
  await mount(plan, false)
  await context()
  await act(async () => menuItem('Переименовать').click())
  await act(async () => document.querySelector('dialog form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })))
  expect(rename).toHaveBeenCalledWith(plan.id, plan.name)
  expect(editor.actions.openPlan).toHaveBeenCalledWith(data.currentPlanId)
})

it('copies and exports a saved snapshot without opening or replacing the current plan', async () => {
  const copy = vi.spyOn(api, 'copySaved').mockResolvedValue({} as never)
  const open = vi.spyOn(window, 'open').mockReturnValue(null)
  await mount({ ...plan, id: 'saved:snapshot-id', kind: 'saved' }, false)
  await context()
  await act(async () => menuItem('Сохранить копию').click())
  await act(async () => document.querySelector('dialog form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })))
  expect(copy).toHaveBeenCalledWith('snapshot-id', plan.name)
  await context()
  await act(async () => menuItem('Экспортировать JSON').click())
  expect(open).toHaveBeenCalledWith('/api/saved/snapshot-id/export', '_blank', 'noreferrer')
  expect(editor.actions.openPlan).not.toHaveBeenCalled()
})

it('downloads a kernel report with session authentication without opening another window or changing the current plan', async () => {
  const report = { назначено_заявок: 12 }
  const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify(report), { headers: { 'Content-Type': 'application/json' } }))
  vi.stubGlobal('fetch', fetch)
  const download = vi.spyOn(projectFiles, 'downloadText').mockImplementation(() => {})
  const open = vi.spyOn(window, 'open').mockReturnValue(null)
  sessionStorage.setItem('kernel-session', 'tree-export-session')
  await mount()
  await context()
  await act(async () => menuItem('Экспортировать JSON').click())
  expect(fetch).toHaveBeenCalledWith('/api/exports/export.json?day_id=demo&plan_id=p-0101&lang=ru', expect.objectContaining({ method: 'GET', headers: { 'X-Session': 'tree-export-session' } }))
  expect(download).toHaveBeenCalledWith(`${plan.name}.json`, JSON.stringify(report, null, 2), 'application/json;charset=utf-8')
  expect(open).not.toHaveBeenCalled()
  expect(editor.actions.openPlan).not.toHaveBeenCalled()
})

it('compares a saved snapshot with the current and baseline plans without selecting it', async () => {
  const preview = vi.spyOn(api, 'previewSaved').mockResolvedValue({ optimized: { id: 'preview-plan' } } as never)
  const load = vi.spyOn(api, 'loadSaved')
  await mount({ ...plan, id: 'saved:snapshot-id', kind: 'saved' }, false)
  await context()
  await act(async () => menuItem('Сравнить').click())
  expect(preview).toHaveBeenCalledWith('snapshot-id')
  expect(editor.actions.compare).toHaveBeenCalledWith(data.currentPlanId, 'preview-plan', data.currentId)
  await context()
  await act(async () => menuItem('Сравнить с базовым').click())
  expect(editor.actions.compare).toHaveBeenCalledWith(baseline.id, 'preview-plan', data.currentId)
  expect(load).not.toHaveBeenCalled()
  expect(editor.actions.openPlan).not.toHaveBeenCalled()
})

it('saves directly and offers a separate named copy action', async () => {
  const command = await mount()
  await context()
  await act(async () => menuItem('Сохранить').click())
  expect(command).toHaveBeenCalledWith(expect.objectContaining({ name: 'kernel.save', plan_id: plan.id, args: { name: plan.name } }))
  expect(document.querySelector('dialog')).toBeNull()
  await context()
  await act(async () => menuItem('Сохранить копию').click())
  expect(document.querySelector('dialog input')).not.toBeNull()
  expect(document.querySelector('dialog h2')?.textContent).toBe('Сохранить копию')
})
