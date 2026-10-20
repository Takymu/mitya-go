// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { DataContext } from '../src/data/hooks'
import type { DataStore } from '../src/data/store'
import { ContextChip } from '../src/shell/ContextChip'
import { EditorContext, type EditorContextValue } from '../src/shell/editor-context'
import { DayContextMenu } from '../src/tree/DayContextMenu'
import type { TreeProject } from '../src/tree/project-tree'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const mocks = vi.hoisted(() => ({ projects: [] as TreeProject[] }))
vi.mock('../src/tree/useProjects', () => ({ useProjects: () => ({ projects: mocks.projects }) }))
vi.mock('../src/tree/useDayPlanning', () => ({ useDayPlanning: () => ({ create: vi.fn(), configure: vi.fn() }) }))

let host: HTMLElement
let root: Root
let editor: EditorContextValue
let command: ReturnType<typeof vi.fn>
let invalidate: ReturnType<typeof vi.fn>

beforeEach(() => {
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true
    this.querySelector<HTMLInputElement>('input')?.focus()
  }
  mocks.projects = [
    { id: 'today', title: 'Сегодня', date: '2026-10-20', zone: null, zoneTitle: null, plans: [] },
    { id: 'other', title: 'Другой день', date: '2026-10-21', zone: null, zoneTitle: null, plans: [] },
  ]
  editor = { dayId: 'today', days: [{ id: 'today', name: 'Устаревшее название', date: '2020-01-01' }], busy: false, setDay: vi.fn() } as unknown as EditorContextValue
  command = vi.fn().mockResolvedValue({})
  invalidate = vi.fn()
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
})

afterEach(() => {
  act(() => root.unmount())
  host.remove()
})

function renderChip() {
  const store = { transport: { command }, invalidate } as unknown as DataStore
  act(() => root.render(<DataContext.Provider value={store}><EditorContext.Provider value={editor}><ContextChip /></EditorContext.Provider></DataContext.Provider>))
}

function setInput(input: HTMLInputElement, value: string) {
  act(() => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, value)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

it('keeps the metadata dialog after the menu closes and persists name and ISO date', async () => {
  renderChip()
  expect(host.querySelector('.sh-chip-area')?.textContent).toBe('Сегодня')
  act(() => host.querySelector<HTMLButtonElement>('.sh-chip')!.click())
  const menu = document.querySelector<HTMLElement>('[role="menu"]')!
  expect(menu.textContent).not.toContain('Открыть день')
  expect(menu.textContent).not.toContain('Переместить выше')
  expect(menu.textContent).not.toContain('Переместить ниже')
  act(() => [...menu.querySelectorAll<HTMLButtonElement>('button')].find((button) => button.textContent === 'Переименовать…')!.click())
  expect(document.querySelector('[role="menu"]')).toBeNull()
  const dialog = document.querySelector<HTMLDialogElement>('.tr-day-meta-dialog')!
  expect(dialog.open).toBe(true)
  const name = dialog.querySelector<HTMLInputElement>('input:not([type="date"])')!
  const date = dialog.querySelector<HTMLInputElement>('input[type="date"]')!
  expect(document.activeElement).toBe(name)
  setInput(name, 'Новый день')
  setInput(date, '2026-10-22')
  await act(async () => dialog.querySelector('form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })))
  expect(command).toHaveBeenCalledWith({ name: 'data-beeline.update-day', day_id: 'today', args: { title: 'Новый день', date: '2026-10-22' } })
  expect(invalidate).toHaveBeenCalledOnce()
  expect(document.querySelector('.tr-day-meta-dialog')).toBeNull()
  mocks.projects[0] = { ...mocks.projects[0], title: 'Новый день', date: '2026-10-22' }
  renderChip()
  expect(host.querySelector('.sh-chip-area')?.textContent).toBe('Новый день')
})

it('keeps Open day for another day and disables planning only while busy', () => {
  const returnFocus = document.createElement('button')
  host.append(returnFocus)
  const target = mocks.projects[1]
  const draw = () => act(() => root.render(<EditorContext.Provider value={editor}><DayContextMenu project={target} x={0} y={0} returnFocus={returnFocus} onClose={vi.fn()} onCreate={vi.fn()} onSettings={vi.fn()} onEdit={vi.fn()} /></EditorContext.Provider>))
  draw()
  const actions = [...document.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')]
  expect(actions.find((button) => button.textContent === 'Открыть день')?.disabled).toBe(false)
  expect(actions.find((button) => button.textContent === 'Создать план')?.disabled).toBe(false)
  editor = { ...editor, busy: true }
  draw()
  expect([...document.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')].find((button) => button.textContent === 'Создать план')?.disabled).toBe(true)
})

it('focuses the date picker and holds the dialog open while a failed save is pending', async () => {
  let rejectSave: (reason: Error) => void = () => undefined
  command.mockImplementation(() => new Promise((_, reject) => { rejectSave = reject }))
  renderChip()
  act(() => host.querySelector<HTMLButtonElement>('.sh-chip')!.click())
  const menu = document.querySelector<HTMLElement>('[role="menu"]')!
  act(() => [...menu.querySelectorAll<HTMLButtonElement>('button')].find((button) => button.textContent === 'Изменить дату…')!.click())
  const dialog = document.querySelector<HTMLDialogElement>('.tr-day-meta-dialog')!
  const date = dialog.querySelector<HTMLInputElement>('input[type="date"]')!
  expect(document.activeElement).toBe(date)
  setInput(date, '2026-10-23')
  const submit = () => dialog.querySelector('form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true }))
  act(submit)
  act(submit)
  expect(command).toHaveBeenCalledOnce()
  expect(dialog.querySelector('form')?.getAttribute('aria-busy')).toBe('true')
  const cancel = new Event('cancel', { bubbles: true, cancelable: true })
  act(() => dialog.dispatchEvent(cancel))
  expect(cancel.defaultPrevented).toBe(true)
  expect(document.querySelector('.tr-day-meta-dialog')).toBe(dialog)
  await act(async () => rejectSave(new Error('offline')))
  expect(dialog.querySelector('[role="alert"]')?.textContent).toContain('Не удалось изменить день')
  expect(dialog.querySelector('form')?.getAttribute('aria-busy')).toBe('false')
  expect(invalidate).not.toHaveBeenCalled()
  act(() => dialog.dispatchEvent(new Event('cancel', { bubbles: true, cancelable: true })))
  expect(document.querySelector('.tr-day-meta-dialog')).toBeNull()
})
