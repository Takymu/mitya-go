// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import { FileMenu } from './FileMenu'

const commands = new Map<string, { run: () => void }>()
vi.mock('../commands/registry', () => ({
  useCommand: (command: { id: string; run: () => void }) => { commands.set(command.id, command) },
  useCommandList: () => [],
  runCommand: vi.fn(),
}))
vi.mock('../shell/editor-context', () => ({ useEditor: () => ({
  actions: { listSaved: vi.fn() }, dialogs: {}, panels: {}, selection: { orders: [], engineers: [] },
  busy: false, review: null, upload: vi.fn(), uploading: false, days: [], dayId: 'day',
  setDay: vi.fn(), plan: { id: 'plan' }, scenario: null, mine: null, job: null,
}) }))
vi.mock('../shell/ContextChip', () => ({ useDismiss: () => ({ current: null }) }))
vi.mock('../shell/UndoButton', () => ({ UndoButton: () => null, UndoFeedback: () => null }))
vi.mock('../settings/SettingsDialog', () => ({ Modal: () => null }))

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
let root: Root | null = null
let host: HTMLDivElement

afterEach(() => {
  act(() => root?.unmount())
  host.remove()
  commands.clear()
})

it('keeps Save Copy open and retains its draft when tabbing through the form', () => {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  act(() => root!.render(<FileMenu />))
  act(() => commands.get('file.save-copy')!.run())
  const input = host.querySelector<HTMLInputElement>('.fm-save input')!
  act(() => {
    input.value = 'Мой вариант'
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
  act(() => input.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', code: 'Tab', bubbles: true })))
  expect(host.querySelector('.fm-save')).not.toBeNull()
  expect(host.querySelector<HTMLInputElement>('.fm-save input')?.value).toBe('Мой вариант')
})
