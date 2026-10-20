// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { TopBar } from '../src/shell/TopBar'

const editor = vi.hoisted(() => ({
  actions: {},
  dialogs: { openDialog: vi.fn() },
  panels: { left: { open: true }, right: { open: true }, toggle: vi.fn() },
  selection: { orders: [], engineers: [] },
  busy: false,
  review: null,
  upload: vi.fn(),
  uploading: false,
  days: [],
  dayId: '',
  setDay: vi.fn(),
  plan: null,
  scenario: null,
  mine: null,
  job: null,
}))

vi.mock('../src/shell/editor-context', () => ({ useEditor: () => editor }))
vi.mock('../src/shell/ContextChip', async (original) => ({
  ...await original<typeof import('../src/shell/ContextChip')>(),
  ContextChip: () => null,
}))
vi.mock('../src/shell/WorkspaceSwitcher', () => ({ WorkspaceSwitcher: () => null }))
vi.mock('../src/shell/UndoButton', () => ({ UndoButton: () => null, UndoFeedback: () => null }))

let root: Root
let host: HTMLDivElement

beforeEach(async () => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  vi.clearAllMocks()
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => root.render(<TopBar />))
})

afterEach(() => {
  act(() => root.unmount())
  host.remove()
})

it('opens command search from Go and reserves the right edge for its panel toggle', () => {
  const rightButtons = host.querySelectorAll<HTMLButtonElement>('.sh-top-right button')
  expect(rightButtons).toHaveLength(1)
  expect(rightButtons[0].title).toContain('Ctrl+Alt+B')
  expect(host.querySelector('button[aria-label="Поиск команд"]')).toBeNull()
  act(() => rightButtons[0].click())
  expect(editor.panels.toggle).toHaveBeenCalledWith('right')

  act(() => host.querySelector<HTMLButtonElement>('.fm-box > button')!.click())
  const go = [...host.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')].find((button) => button.textContent === 'Переход')!
  act(() => go.click())
  const menu = host.querySelector('[role="menu"][aria-label="Переход"]')!
  const search = [...menu.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')].find((button) => button.textContent?.includes('Поиск команд'))!
  expect(search.disabled).toBe(false)
  expect(search.querySelector('kbd')?.textContent).toBe('Ctrl+K')

  act(() => search.click())

  expect(editor.dialogs.openDialog).toHaveBeenCalledTimes(1)
  expect(editor.dialogs.openDialog).toHaveBeenCalledWith('palette')
  expect(host.querySelector('[role="menu"]')).toBeNull()
  expect(document.activeElement).toBe(host.querySelector('.fm-box > button'))
})

it('keeps command search available through Ctrl+K', () => {
  const event = new KeyboardEvent('keydown', { code: 'KeyK', key: 'k', ctrlKey: true, bubbles: true, cancelable: true })
  act(() => window.dispatchEvent(event))

  expect(event.defaultPrevented).toBe(true)
  expect(editor.dialogs.openDialog).toHaveBeenCalledTimes(1)
  expect(editor.dialogs.openDialog).toHaveBeenCalledWith('palette')
})
