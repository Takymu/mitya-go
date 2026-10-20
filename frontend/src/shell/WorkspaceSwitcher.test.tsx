// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'

import type { EditorContextValue } from './editor-context'
import { WorkspaceSwitcher } from './WorkspaceSwitcher'

let editor: EditorContextValue
vi.mock('./editor-context', async (importOriginal) => ({ ...await importOriginal<typeof import('./editor-context')>(), useEditor: () => editor }))
vi.mock('../data/hooks', () => ({ usePlanTree: () => ({ data: null }) }))
vi.mock('../day/day-mode', () => ({ useDayMode: () => 'simulation' }))
vi.mock('../commands/registry', () => ({ useCommand: () => undefined }))
vi.mock('../i18n/I18nProvider', () => ({ useT: () => (key: string) => key }))
Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

it('defers comparison plan requests until Analysis is open', () => {
  const request = vi.fn()
  editor = {
    workspace: 'planning',
    plan: { id: 'p1', metrics: { assigned: 1, orders_total: 2 } },
    review: null,
    analysisPair: { a: 'baseline', b: 'p2' },
    compared: { byId: {}, request },
    sim: { clock: 0, range: [0, 1], playing: false },
    simTouched: false,
    kernelDay: false,
    kernel: {},
    setWorkspace: vi.fn(),
  } as unknown as EditorContextValue
  const host = document.createElement('div')
  const root = createRoot(host)

  act(() => root.render(<WorkspaceSwitcher />))
  expect(request).not.toHaveBeenCalled()

  editor = { ...editor, workspace: 'analysis' }
  act(() => root.render(<WorkspaceSwitcher />))
  expect(request).toHaveBeenCalledWith('p1')
  expect(request).toHaveBeenCalledWith('p2')

  act(() => root.unmount())
})
