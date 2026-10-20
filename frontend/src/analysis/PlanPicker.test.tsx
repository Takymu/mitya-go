// @vitest-environment jsdom
import { act, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import { Maximizable } from '../shell/Maximizable'
import { AnalysisFullscreen } from './AnalysisFullscreen'
import { PlanPicker } from './PlanPicker'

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
  mount(<PlanPicker pair={{ a: 'old', b: 'new' }} options={[{ id: 'old', title: 'Базовый' }, { id: 'new', title: 'Текущий' }, { id: 'saved', title: 'Сохранённый' }]} />)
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
