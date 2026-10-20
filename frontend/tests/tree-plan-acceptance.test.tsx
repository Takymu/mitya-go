// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { DataContext } from '../src/data/hooks'
import { createDataStore, type Transport } from '../src/data/store'
import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { I18nProvider } from '../src/i18n/I18nProvider'
import { PlanList } from '../src/tree/ProjectTree'
import type { TreePlan } from '../src/tree/project-tree'
import type { Projects } from '../src/tree/useProjects'

const editor = vi.hoisted(() => ({ busy: false, review: null, sim: { playing: false }, actions: { compare: vi.fn(), selectForExecution: vi.fn(), openPlan: vi.fn() } }))
vi.mock('../src/shell/editor-context', () => ({ useEditor: () => editor }))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
let root: Root
let host: HTMLDivElement
const summary = { emergencies: 2, emergencyTotal: 3, placed: 12, total: 15, engineers: 4, km: 56.5 }
const accepted: TreePlan = { id: 'p-accepted', name: 'Утренний план', status: 'selected', baseline: false, running: false, summary, engine: null, kind: 'plan' }
const draft: TreePlan = { ...accepted, id: 'p-candidate', name: 'Новый вариант', status: 'draft', summary: { ...summary, emergencies: 3, placed: 14, engineers: 5, km: 60 } }
const data: Projects = { projects: [], currentId: 'demo', currentPlanId: draft.id, today: '2026-10-20', fromKernel: true, kernelDays: new Set(['demo']), open: vi.fn(), hover: vi.fn(), refreshSaved: vi.fn(), recent: [] }

beforeEach(() => {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  Object.defineProperty(HTMLDialogElement.prototype, 'showModal', { configurable: true, value() { this.open = true } })
  editor.actions.selectForExecution.mockResolvedValue(true)
})
afterEach(() => {
  act(() => root.unmount())
  host.remove()
  vi.clearAllMocks()
})

async function mount(plans = [draft, accepted], projects: Projects = data, transport?: Transport) {
  await act(async () => root.render(<I18nProvider><DataContext.Provider value={createDataStore(transport ?? fixtureTransport({}, { plans: plans.map((plan) => plan.id) }))}><PlanList plans={plans} data={projects} dayId={projects.currentId} label="Планы" /></DataContext.Provider></I18nProvider>))
}
function button(label: string) {
  const result = [...host.querySelectorAll<HTMLButtonElement>('button')].find((item) => item.getAttribute('aria-label') === label || item.textContent === label)
  if (!result) {
    throw new Error(`Missing button ${label}`)
  }
  return result
}

it('keeps acceptance above considered variants while the opened draft stays distinct', async () => {
  await mount()
  const groups = [...host.querySelectorAll('.tr-plan-group')]
  expect(groups[0].textContent).toContain('Принятый план')
  expect(groups[0].textContent).toContain(accepted.name)
  expect(groups[1].textContent).toContain('Рассмотренные варианты')
  expect(groups[1].textContent).toContain(draft.name)
  expect(host.querySelector('.tr-plan.is-current')?.textContent).toContain(draft.name)
  await mount([draft])
  expect(host.textContent).toContain('План на день не принят')
  expect(host.querySelector('.tr-plan-group')?.textContent).not.toContain(draft.name)
})

it('shows every considered option and the unaccepted state for an empty day', async () => {
  const options = Array.from({ length: 6 }, (_, index) => ({ ...draft, id: `option-${index}`, name: `Вариант ${index}` }))
  await mount(options)
  expect(host.querySelectorAll('.tr-plan')).toHaveLength(6)
  expect(host.querySelector('.tr-more')).toBeNull()
  await mount([])
  expect(host.textContent).toContain('План на день не принят')
})

it('shows validator figures and differences before accepting, and restores focus on cancel', async () => {
  await mount()
  const trigger = button('Принять план на этот день')
  trigger.focus()
  await act(async () => trigger.click())
  const dialog = host.querySelector('dialog')!
  expect(dialog.open).toBe(true)
  expect(dialog.textContent).toContain('14/15')
  expect(dialog.textContent).toContain('3/3')
  expect(dialog.textContent).toContain('+2')
  expect(dialog.textContent).toContain('+1')
  expect(editor.actions.selectForExecution).not.toHaveBeenCalled()
  await act(async () => button('Отмена').click())
  expect(host.querySelector('dialog')).toBeNull()
  expect(document.activeElement).toBe(trigger)
})

it('waits for acceptance and retains the dialog after a failed command', async () => {
  let resolve!: (success: boolean) => void
  editor.actions.selectForExecution.mockImplementation(() => new Promise<boolean>((done) => { resolve = done }))
  await mount()
  await act(async () => button('Принять план на этот день').click())
  await act(async () => button('Принять').click())
  expect(editor.actions.selectForExecution).toHaveBeenCalledWith(draft.id)
  expect(button('Принять').disabled).toBe(true)
  await act(async () => resolve(false))
  expect(host.querySelector('[role="alert"]')?.textContent).toContain('Не удалось принять план')
  expect(button('Принять').disabled).toBe(false)
  expect(document.activeElement).toBe(button('Принять'))
})


it('loads the selected candidate order total and accepts only after confirmation', async () => {
  const target = { ...draft, summary: { ...draft.summary!, placed: 8, total: null } }
  await mount([target])
  const trigger = button('Принять план на этот день')
  trigger.focus()
  await act(async () => trigger.click())
  expect(host.querySelector('.tr-accept-summary')?.textContent).toContain(`8/${fixture('kernel.plan').orders.length}`)
  await act(async () => button('Принять').click())
  expect(editor.actions.selectForExecution).toHaveBeenCalledWith(target.id)
  expect(host.querySelector('dialog')).toBeNull()
  expect(document.activeElement).toBe(trigger)
})

it('keeps two action slots and compares with accepted even when another draft is open', async () => {
  await mount()
  const rows = host.querySelectorAll('.tr-plan')
  expect(rows[0].querySelectorAll('.tr-plan-actions > *')).toHaveLength(2)
  expect(rows[1].querySelectorAll('.tr-plan-actions > *')).toHaveLength(2)
  expect(rows[0].querySelector<HTMLButtonElement>('[aria-label="Сравнить"]')!.disabled).toBe(true)
  await act(async () => rows[1].querySelector<HTMLButtonElement>('[aria-label="Сравнить"]')!.click())
  expect(editor.actions.compare).toHaveBeenCalledWith(accepted.id, draft.id, data.currentId)
  expect(button('Принять план на этот день').disabled).toBe(false)
  await mount([draft])
  expect(button('Сравнить').disabled).toBe(true)
})

it('keeps the canonical accepted plan visible when the status filter shows only drafts', async () => {
  await mount([draft], { ...data, projects: [{ id: data.currentId, title: 'День', date: data.today, zone: null, zoneTitle: null, plans: [draft, accepted] }] })
  expect(host.querySelector('.tr-plan-group')?.textContent).toContain(accepted.name)
  expect(host.textContent).not.toContain('План на день не принят')
  const compare = host.querySelector<HTMLButtonElement>('.tr-plan.is-current [aria-label="Сравнить"]')!
  await act(async () => compare.click())
  expect(editor.actions.compare).toHaveBeenCalledWith(accepted.id, draft.id, data.currentId)
})

it('keeps plan names separate from recommendation and notes badges', async () => {
  host.className = 'tr-left'
  document.documentElement.style.setProperty('--popover-gap', '10px')
  await mount([{ ...draft, recommended: true, notes: [{ key: 'ui.tree.plan.running', params: {} }] }])
  const title = host.querySelector('.tr-plan-title')!
  expect(title.textContent).toBe(draft.name)
  expect(title.querySelector('.tr-badge')).toBeNull()
  expect(host.querySelector('.tr-plan-meta .tr-recommended')).not.toBeNull()
  const notes = host.querySelector<HTMLButtonElement>('.tr-notes-mark')!
  expect(notes.getAttribute('aria-expanded')).toBe('false')
  await act(async () => notes.click())
  expect(notes.getAttribute('aria-expanded')).toBe('true')
  expect(document.querySelector('.tr-plan-notes')?.textContent).toBe('Новый план')
})

it('loads validator metrics when the tree summary is absent after a cold restart', async () => {
  const view = fixture('kernel.plan')
  const target = { ...draft, id: view.plan!.id, summary: null }
  await mount([target])
  await act(async () => button('Принять план на этот день').click())
  const placed = view.metrics.find((metric) => metric.key === 'kernel.placed')!.value
  expect(host.querySelector('.tr-accept-summary')?.textContent).toContain(`${placed}/${view.orders.length}`)
  expect(host.querySelector('[role="alert"]')).toBeNull()
  expect(button('Принять').disabled).toBe(false)
  await act(async () => button('Принять').click())
  expect(editor.actions.selectForExecution).toHaveBeenCalledWith(target.id)
  expect(host.querySelector('dialog')).toBeNull()
})

it('loads cold candidate and accepted metrics before showing their signed differences', async () => {
  const previous = fixture('kernel.plan')
  const candidate = fixture('kernel.plan')
  previous.plan = { ...previous.plan!, id: accepted.id }
  candidate.plan = { ...candidate.plan!, id: draft.id }
  candidate.metrics = candidate.metrics.map((metric) => metric.key === 'kernel.placed' ? { ...metric, value: metric.value - 2 } : metric.key === 'kernel.engineers' ? { ...metric, value: metric.value + 1 } : metric)
  const transport = fixtureTransport({ query: async (name, args) => {
    expect(name).toBe('kernel.plan')
    return (args.plan_id === accepted.id ? previous : candidate) as never
  } }, { plans: [accepted.id, draft.id] })
  const query = vi.spyOn(transport, 'query')
  await mount([{ ...draft, summary: null }, { ...accepted, summary: null }], data, transport)
  await act(async () => button('Принять план на этот день').click())
  expect(query).toHaveBeenCalledWith('kernel.plan', { day_id: data.currentId, plan_id: accepted.id })
  expect(query).toHaveBeenCalledWith('kernel.plan', { day_id: data.currentId, plan_id: draft.id })
  const rows = [...host.querySelectorAll('.tr-accept-summary tbody tr')]
  expect(rows.find((row) => row.textContent?.includes('Заявки'))?.querySelector('td:last-child')?.textContent).toBe('-2')
  expect(rows.find((row) => row.textContent?.includes('Инженеры'))?.querySelector('td:last-child')?.textContent).toBe('+1')
  expect(button('Принять').disabled).toBe(false)
  expect(editor.actions.selectForExecution).not.toHaveBeenCalled()
})

it('collapses stale computed plans at the bottom and keeps manual stale variants visible', async () => {
  const stale = { ...draft, id: 'old-computed', name: 'Старый расчёт', stale: true }
  const manual = { ...draft, id: 'old-manual', name: 'Ручной вариант', stale: true, edited: true }
  const recomputed = { ...manual, id: 'already-recomputed', name: 'Пересчитанный источник', recomputed: true }
  await mount([stale, manual, recomputed, draft, accepted])
  const groups = [...host.querySelectorAll('.tr-plan-group')]
  expect(groups.at(-1)?.getAttribute('aria-label')).toBe('Устаревшие')
  expect(groups[1].textContent).toContain(manual.name)
  expect(groups[1].textContent).toContain('Требует пересчёта')
  expect(host.textContent).not.toContain(stale.name)
  expect(host.textContent).not.toContain(recomputed.name)
  const toggle = host.querySelector<HTMLButtonElement>('.tr-obsolete-toggle')!
  expect(toggle.getAttribute('aria-expanded')).toBe('false')
  await act(async () => toggle.click())
  expect(toggle.getAttribute('aria-expanded')).toBe('true')
  expect(groups.at(-1)?.textContent).toContain(stale.name)
  expect(groups.at(-1)?.textContent).toContain(recomputed.name)
  expect(host.querySelectorAll('[aria-label="Принять план на этот день"]')).toHaveLength(1)
  await act(async () => toggle.click())
  expect(host.textContent).not.toContain(stale.name)
})
