// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { DataContext } from '../src/data/hooks'
import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { forgetCompute } from '../src/data/last-compute'
import { createDataStore, type Transport } from '../src/data/store'
import { useKernelPlanning, type RecomputeMode } from '../src/data/useKernelPlanning'
import { KernelError } from '../src/kernel/client'
import { PlanList } from '../src/tree/ProjectTree'
import type { TreePlan } from '../src/tree/project-tree'
import type { Projects } from '../src/tree/useProjects'

const editor = vi.hoisted(() => ({ busy: false, review: null, sim: { playing: false }, actions: { compare: vi.fn(), openPlan: vi.fn(), selectForExecution: vi.fn(), recomputePlan: async (_source: unknown, _mode: string): Promise<boolean> => false } }))
vi.mock('../src/shell/editor-context', () => ({ useEditor: () => editor }))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let host: HTMLDivElement
let root: Root
const view = fixture('kernel.plan')
const source = { ...view.plan!, version: 7 }
const plan: TreePlan = { id: source.id, name: 'Ручной вариант', status: 'draft', baseline: false, running: false, summary: null, engine: null, kind: 'plan', stale: true, edited: true }
const data: Projects = { projects: [], currentId: source.day_id, currentPlanId: source.id, today: '2026-10-20', fromKernel: true, kernelDays: new Set([source.day_id]), open: vi.fn(), hover: vi.fn(), refreshSaved: vi.fn(), recent: [] }

function Harness({ projects }: { projects: Projects }) {
  const planning = useKernelPlanning({ dayId: projects.currentId, enabled: true, base: null, currentPlanId: source.id, currentPlanVersion: source.version, onDone: editor.actions.openPlan })
  editor.actions.recomputePlan = planning.recompute
  return <PlanList plans={[plan]} data={projects} dayId={source.day_id} label="Планы" />
}

beforeEach(() => {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', { configurable: true, value() { this.open = true } })
})

afterEach(() => {
  act(() => root.unmount())
  host.remove()
  forgetCompute()
  vi.clearAllMocks()
})

async function mount(overrides: Partial<Transport> = {}, projects = data) {
  const transport = fixtureTransport({ query: async () => ({ ...view, plan: source }) as never, ...overrides })
  const start = vi.spyOn(transport, 'startOperation')
  const query = vi.spyOn(transport, 'query')
  await act(async () => root.render(<DataContext.Provider value={createDataStore(transport)}><Harness projects={projects} /></DataContext.Provider>))
  const trigger = host.querySelector<HTMLButtonElement>('[aria-label="Пересчитать"]')!
  trigger.focus()
  await act(async () => trigger.click())
  return { start, query, trigger }
}

async function submit() {
  await act(async () => host.querySelector('dialog form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })))
}

it.each(['minimal', 'balanced', 'free'] as RecomputeMode[])('starts %s recompute through the existing compute lifecycle', async (mode) => {
  const { start } = await mount()
  expect(host.querySelector('dialog')?.open).toBe(true)
  expect(host.querySelector<HTMLInputElement>('input[value="minimal"]')!.checked).toBe(true)
  expect(document.activeElement).toBe(host.querySelector('input[value="minimal"]'))
  expect(host.querySelectorAll('input[type="radio"]')).toHaveLength(3)
  expect(host.querySelector('dialog')?.textContent).toContain('МинимальноСбалансированноСвободно')
  await act(async () => host.querySelector<HTMLInputElement>(`input[value="${mode}"]`)!.click())
  await submit()
  expect(start).toHaveBeenCalledWith('kernel.compute', { day_id: source.day_id, plan_id: source.id, expected_version: 7, args: { recompute_mode: mode } }, expect.any(String))
  expect(host.querySelector('dialog')).toBeNull()
  expect(editor.actions.openPlan).toHaveBeenCalledOnce()
})

it('restores focus when cancelled without computing', async () => {
  const { start, trigger } = await mount()
  await act(async () => host.querySelector<HTMLButtonElement>('dialog button[type="button"]')!.click())
  expect(host.querySelector('dialog')).toBeNull()
  expect(start).not.toHaveBeenCalled()
  expect(document.activeElement).toBe(trigger)
})

it('retains the dialog and enables retry after a failed start', async () => {
  const { start } = await mount({ startOperation: async () => { throw new KernelError(409) } })
  await submit()
  expect(host.querySelector('dialog')).not.toBeNull()
  expect(host.querySelector('[role="alert"]')?.textContent).toContain('Не удалось запустить пересчёт')
  const confirm = host.querySelector<HTMLButtonElement>('button[type="submit"]')!
  expect(confirm.disabled).toBe(false)
  expect(document.activeElement).toBe(confirm)
  expect(editor.actions.openPlan).not.toHaveBeenCalled()
  await submit()
  expect(start).toHaveBeenCalledTimes(2)
})

it('loads and recomputes a noncurrent project in its owning day, then opens the result there', async () => {
  const projects = { ...data, currentId: 'another-day', projects: [{ id: source.day_id, title: 'Другой день', date: data.today, zone: null, zoneTitle: null, plans: [plan] }] }
  const { start, query } = await mount({}, projects)
  expect(query).toHaveBeenCalledWith('kernel.plan', { day_id: source.day_id, plan_id: source.id })
  expect(query).not.toHaveBeenCalledWith('kernel.plan', { day_id: projects.currentId, plan_id: source.id })
  await submit()
  expect(start).toHaveBeenCalledWith('kernel.compute', expect.objectContaining({ day_id: source.day_id, plan_id: source.id, args: { recompute_mode: 'minimal' } }), expect.any(String))
  expect(editor.actions.openPlan).toHaveBeenCalledWith(expect.any(String), source.day_id)
  expect(host.querySelector('dialog')).toBeNull()
})
