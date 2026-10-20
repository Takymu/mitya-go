// @vitest-environment jsdom
import { act, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import { tr } from '../i18n/i18n'
import { Maximizable } from '../shell/Maximizable'
import type { Metrics, Plan, SavedPlan, Variant } from '../types'
import type { TreePlan } from '../tree/project-tree'
import { AnalysisFullscreen } from './AnalysisFullscreen'
import { PlanPicker, planOptions, shownPair } from './PlanPicker'

const { setAnalysisPair } = vi.hoisted(() => ({ setAnalysisPair: vi.fn() }))
vi.mock('../shell/editor-context', () => ({ useEditor: () => ({ setAnalysisPair }) }))

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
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

function press(button: HTMLButtonElement, key: string, ctrlKey = false) {
  act(() => button.dispatchEvent(new KeyboardEvent('keydown', { key, code: key === ' ' ? 'Space' : key, ctrlKey, bubbles: true })))
}

it('selects plans with keyboard and pointer, excludes the other side, and swaps', () => {
  mount(<PlanPicker pair={{ a: 'old', b: 'new' }} options={[
    { id: 'old', title: 'Базовый', group: 'considered', baseline: true, time: null, figures: '' },
    { id: 'new', title: 'Текущий', group: 'accepted', baseline: false, time: null, figures: '' },
    { id: 'saved', title: 'Сохранённый', group: 'considered', baseline: false, time: null, figures: '' },
  ]} />)
  const [before, after] = [...host.querySelectorAll<HTMLButtonElement>('[role="combobox"]')]
  expect(host.querySelector('select')).toBeNull()
  expect(before.textContent).toContain('АбылоБазовый')
  expect(after.textContent).toContain('БсталоТекущий')
  act(() => before.focus())
  press(before, 'End')
  expect(before.getAttribute('aria-expanded')).toBe('true')
  expect(document.activeElement).toBe(before)
  expect(host.querySelector('[role="option"][aria-disabled="true"]')?.textContent).toBe('Текущий')
  act(() => host.querySelector<HTMLElement>('[role="option"][aria-disabled="true"]')!.click())
  expect(setAnalysisPair).not.toHaveBeenCalled()
  press(before, 'Enter')
  expect(setAnalysisPair).toHaveBeenLastCalledWith({ a: 'saved', b: 'new' })
  expect(before.getAttribute('aria-expanded')).toBe('false')
  press(before, 'ArrowDown')
  expect(before.getAttribute('aria-activedescendant')).toContain('saved')
  press(before, 'Home')
  expect(before.getAttribute('aria-activedescendant')).toContain('old')
  press(before, 'с')
  expect(before.getAttribute('aria-activedescendant')).toContain('saved')
  press(before, 'Escape')
  expect(host.querySelector('[role="listbox"]')).toBeNull()
  act(() => after.click())
  act(() => host.querySelector<HTMLElement>('[role="option"][id$="-saved"]')!.click())
  expect(setAnalysisPair).toHaveBeenLastCalledWith({ a: 'old', b: 'saved' })
  act(() => host.querySelector<HTMLButtonElement>('.an-swap')!.click())
  expect(setAnalysisPair).toHaveBeenLastCalledWith({ a: 'new', b: 'old' })
})

it('lists every kernel plan with tree names, time and figures and compares the selected variant', () => {
  const plans: TreePlan[] = [
    treePlan('base', 'Базовый план', 'draft', true),
    treePlan('first', 'Быстрый расчёт', 'draft'),
    treePlan('accepted', 'Ровная загрузка', 'selected'),
  ]
  const pair = shownPair({ a: null, b: null }, 'accepted', null, 'accepted', 'base')
  expect(pair).toEqual({ a: 'accepted', b: 'base' })
  expect(shownPair({ a: 'accepted', b: 'first' }, 'accepted', null, 'base', 'accepted')).toEqual({ a: 'accepted', b: 'first' })
  const options = planOptions(tr, {
    plan: { id: 'accepted', planned_from: '12:40' } as Plan,
    variants: [], mine: null, proposal: null, treePlans: plans,
    kernelTimes: { base: 540, first: 620, accepted: 760 },
  }, pair)
  expect(options.map((option) => [option.id, option.title, option.group, option.time])).toEqual([
    ['base', 'Базовый план', 'considered', '09:00'],
    ['first', 'Быстрый расчёт', 'considered', '10:20'],
    ['accepted', 'Ровная загрузка', 'accepted', '12:40'],
  ])
  mount(<PlanPicker pair={pair} options={options} />)
  const [before, after] = [...host.querySelectorAll<HTMLButtonElement>('[role="combobox"]')]
  act(() => before.click())
  expect(host.querySelectorAll('[role="option"]')).toHaveLength(3)
  expect(host.textContent).toContain('Принятый план')
  expect(host.textContent).toContain('Рассмотренные варианты')
  expect(host.textContent).toContain('база')
  expect(host.textContent).toContain('09:00')
  expect(host.textContent).toContain('7/8')
  press(before, 'End')
  press(before, 'Home')
  expect(before.getAttribute('aria-activedescendant')).toContain('accepted')
  press(before, 'Escape')
  act(() => after.click())
  act(() => host.querySelector<HTMLElement>('[role="option"][id$="-first"]')!.click())
  expect(setAnalysisPair).toHaveBeenLastCalledWith({ a: 'accepted', b: 'first' })
})

it('lists legacy day plans with the tree names and saved snapshots', () => {
  const metrics = { urgent_total: 1, urgent_assigned: 1, assigned: 7, orders_total: 8, engineers_used: 3, distance_total_km: 12 } as Metrics
  const options = planOptions(tr, {
    plan: { id: 'current', name: 'Текущий план', kind: 'optimized', origin: 'solver', planned_from: '11:10', metrics } as Plan,
    variants: [{ plan_id: 'variant', key: 'balanced', title: 'Ровная загрузка', metrics } as Variant],
    mine: null, proposal: null,
    saved: [{ id: 's123', name: 'Сохранённый план', metrics } as SavedPlan],
    knownTimes: { current: '11:10', 'saved:s123': '08:30', baseline: '08:00' },
  }, { a: 'baseline', b: 'current' })
  expect(options.map((option) => option.id)).toEqual(['saved:s123', 'variant', 'current', 'baseline'])
  expect(options.find((option) => option.id === 'saved:s123')).toMatchObject({ title: 'Сохранённый план', time: '08:30' })
  expect(options.find((option) => option.id === 'variant')?.title).toBe(tr('ui.tree.variant.balanced'))
  expect(options.find((option) => option.id === 'baseline')).toMatchObject({ baseline: true, time: '08:00' })
})

function treePlan(id: string, name: string, status: TreePlan['status'], baseline = false): TreePlan {
  return {
    id, name, status, baseline, running: false, engine: null, kind: 'plan',
    summary: { emergencies: 1, emergencyTotal: 2, placed: 7, total: 8, engineers: 3, km: 12 },
  }
}

it('keeps fullscreen inside the toolbar and follows shell keyboard shortcuts', async () => {
  mount(<div className="sh-root"><Maximizable className="sh-full"><div className="an-view"><div className="an-toolbar"><AnalysisFullscreen /></div></div></Maximizable></div>)
  const button = host.querySelector<HTMLButtonElement>('.an-fullscreen')!
  const view = host.querySelector('.sh-view')!
  act(() => button.focus())
  await act(async () => button.click())
  expect(view.classList.contains('is-max')).toBe(true)
  expect(button.closest('.an-toolbar')).not.toBeNull()
  expect(button.getAttribute('aria-pressed')).toBe('true')
  expect(button.getAttribute('aria-label')).toBe('Вернуть на место')
  await act(async () => press(button, 'Escape'))
  expect(view.classList.contains('is-max')).toBe(false)
  expect(button.getAttribute('aria-pressed')).toBe('false')
  act(() => button.focus())
  await act(async () => press(button, ' ', true))
  expect(view.classList.contains('is-max')).toBe(true)
})
