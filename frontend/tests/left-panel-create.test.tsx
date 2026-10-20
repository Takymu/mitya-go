// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'

const create = vi.fn()
vi.mock('../src/tree/useDayPlanning', () => ({ useDayPlanning: () => ({ create, configure: vi.fn() }) }))
vi.mock('../src/tree/useProjects', () => ({
  useCurrentFolderId: () => null,
  useProjects: () => ({ projects: [{ id: 'demo', title: 'Демонстрационный день', plans: [] }], currentId: 'demo' }),
}))
vi.mock('../src/tree/ProjectTree', () => ({ ProjectTree: () => null }))
vi.mock('../src/shell/editor-context', () => ({ useEditor: () => ({ plan: null, simTouched: false, busy: false, uploading: null, actions: {}, dialogs: { openDialog: vi.fn() } }) }))

import { LeftPanel } from '../src/tree/LeftPanel'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

it('creates a plan for the open day from the accent button above the new project', () => {
  const host = document.createElement('div')
  const root = createRoot(host)
  act(() => root.render(<LeftPanel />))
  const buttons = [...host.querySelectorAll<HTMLButtonElement>('.tr-start button')]

  expect(buttons[0].textContent).toBe('Создать план')
  expect(buttons[0].classList.contains('primary')).toBe(true)
  act(() => buttons[0].click())
  expect(create).toHaveBeenCalledOnce()
  act(() => root.unmount())
})
