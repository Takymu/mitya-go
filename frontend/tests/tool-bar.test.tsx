// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { registerCommand } from '../src/commands/registry'
import type { SlotProps } from '../src/slots/types'
import { EditorContext, type EditorContextValue } from '../src/shell/editor-context'
import { ToolBar } from '../src/tools/ToolBar'
import { activeToolId, SELECT_TOOL, setActiveTool, useTools, type Tool } from '../src/tools/registry'
import { resetMarks } from '../src/tools/builtin-tools'
import { useMapInteraction } from '../src/useMapInteraction'

let root: Root
let host: HTMLDivElement
let tools: Tool[] = []
const cleanups: (() => void)[] = []
const selected: SlotProps = { dayId: null, planId: null, planVersion: null, selection: { orders: ['V-001'], engineers: [] }, at: null, workspace: 'planning' }

const actions = {
  assign: vi.fn(async () => ({ ok: true, text: '' })),
  unassign: vi.fn(async () => ({ ok: true, text: '' })),
  togglePinned: vi.fn(),
}

function Harness({ workspace = 'planning', planId = 'p1' }: { workspace?: 'planning' | 'day'; planId?: string }) {
  const map = useMapInteraction()
  tools = useTools(workspace)
  const plan = { id: planId, routes: [{ engineer_id: 'E-01', stops: [{ order_id: 'V-001' }] }] }
  const scenario = { engineers: [{ id: 'E-03', name: 'Иван Петров' }] }
  const editor = { workspace, plan, scenario, actions, selectOrder: map.selectOrder, selectEngineer: map.selectEngineer } as unknown as EditorContextValue
  return <EditorContext.Provider value={editor}>
    <button onClick={() => map.selectOrder('V-001')}>pick order</button>
    <output>{map.selectedOrder}</output>
    <ToolBar />
  </EditorContext.Provider>
}

function button(name: string): HTMLButtonElement {
  return host.querySelector(`button[aria-label="${name}"]`)!
}

function press(code: string) {
  act(() => document.body.dispatchEvent(new KeyboardEvent('keydown', { key: code === 'Escape' ? code : code.slice(3), code, bubbles: true, cancelable: true })))
}

beforeEach(() => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  act(() => root.render(<Harness />))
})

afterEach(() => {
  act(() => root.unmount())
  setActiveTool(SELECT_TOOL)
  resetMarks()
  host.remove()
  for (const cleanup of cleanups.splice(0)) cleanup()
  vi.clearAllMocks()
})

describe('map tool bar', () => {
  it('toggles the clicked tool off and has exactly one pressed button', () => {
    act(() => button('Передать').click())
    expect(button('Передать').getAttribute('aria-pressed')).toBe('true')
    act(() => button('Закрепить').click())
    expect(host.querySelectorAll('[aria-pressed="true"]')).toHaveLength(1)
    expect(button('Передать').getAttribute('aria-pressed')).toBe('false')
    act(() => button('Закрепить').click())
    expect(activeToolId()).toBe(SELECT_TOOL)
    expect(button('Выделение').getAttribute('aria-pressed')).toBe('true')
  })

  it('toggles physical hotkeys while programmatic activation remains idempotent', () => {
    press('KeyM')
    expect(activeToolId()).toBe('move')
    act(() => setActiveTool('move'))
    expect(activeToolId()).toBe('move')
    press('KeyM')
    expect(activeToolId()).toBe(SELECT_TOOL)
  })

  it('escapes the active tool before clearing the selected order', () => {
    act(() => host.querySelector('button')!.click())
    act(() => button('Передать').click())
    press('Escape')
    expect(activeToolId()).toBe(SELECT_TOOL)
    expect(host.querySelector('output')?.textContent).toBe('V-001')
    press('Escape')
    expect(host.querySelector('output')?.textContent).toBe('')
  })

  it('exposes a compact hotkey hint and bottom status for the selected tool', () => {
    act(() => button('Передать').click())
    act(() => button('Передать').dispatchEvent(new MouseEvent('mouseover', { bubbles: true })))
    expect(host.querySelector('.tl-status [role="status"]')?.textContent).toBe('Передать (M)')
    expect(button('Передать').dataset.hint).toBeUndefined()
    act(() => button('Передать').dispatchEvent(new MouseEvent('mouseout', { bubbles: true })))
    expect(button('Передать').getAttribute('aria-keyshortcuts')).toBe('M')
    expect(host.querySelector('.tl-status [role="status"]')?.textContent).toBe('Выберите заявку для передачи')
  })

  it('shows hotkeys on keyboard focus in the bottom status', () => {
    act(() => button('Передать').focus())
    expect(host.querySelector('.tl-status [role="status"]')?.textContent).toBe('Передать (M)')
    act(() => button('Передать').blur())
    expect(host.querySelector('.tl-status [role="status"]')?.textContent).toBe('Выберите заявку или инженера')
  })

  it('requires confirmation before transfer and uses the existing undo command', async () => {
    const undo = vi.fn()
    act(() => { cleanups.push(registerCommand({ id: 'plan.undo', title: 'Undo', enabled: true, run: undo })) })
    act(() => button('Передать').click())
    const move = tools.find((tool) => tool.id === 'move')!
    act(() => move.onOrderClick?.('V-001', selected))
    act(() => move.onEngineerClick?.('E-03', selected))
    expect(actions.assign).not.toHaveBeenCalled()
    expect(host.querySelector('[role="status"]')?.textContent).toBe('Передать V-001 инженеру Иван Петров?')

    await act(async () => { [...host.querySelectorAll<HTMLButtonElement>('.tl-confirm-button')].find((button) => button.textContent === 'Передать заявку')!.click() })
    expect(actions.assign).toHaveBeenCalledWith('V-001', 'E-03', 'best')
    const undoButton = [...host.querySelectorAll<HTMLButtonElement>('.tl-confirm-button')].find((button) => button.textContent === 'Отменить')!
    expect(undoButton.disabled).toBe(false)
    act(() => undoButton.click())
    expect(undo).toHaveBeenCalledOnce()
  })

  it('cancels removal and discards confirmation when switching plans', () => {
    act(() => button('Снять с плана').click())
    const unassign = tools.find((tool) => tool.id === 'unassign')!
    act(() => unassign.onOrderClick?.('V-001', selected))
    expect(actions.unassign).not.toHaveBeenCalled()
    act(() => [...host.querySelectorAll<HTMLButtonElement>('.tl-confirm-button')].find((button) => button.textContent === 'Отмена')!.click())
    expect(host.querySelector('.tl-confirm')).toBeNull()
    expect(actions.unassign).not.toHaveBeenCalled()

    act(() => unassign.onOrderClick?.('V-001', selected))
    act(() => root.render(<Harness planId="p2" />))
    expect(host.querySelector('.tl-confirm')).toBeNull()
    expect(actions.unassign).not.toHaveBeenCalled()
  })

  it('confirms removal and disables the undo action when its command is unavailable', async () => {
    act(() => button('Снять с плана').click())
    act(() => tools.find((tool) => tool.id === 'unassign')!.onOrderClick?.('V-001', selected))
    await act(async () => { host.querySelector<HTMLButtonElement>('.tl-confirm-button')!.click() })
    expect(actions.unassign).toHaveBeenCalledWith('V-001')
    expect([...host.querySelectorAll<HTMLButtonElement>('.tl-confirm-button')].find((button) => button.textContent === 'Отменить')!.disabled).toBe(true)
  })

  it('discards a pending edit on Escape', () => {
    act(() => button('Снять с плана').click())
    act(() => tools.find((tool) => tool.id === 'unassign')!.onOrderClick?.('V-001', selected))
    press('Escape')
    expect(host.querySelector('.tl-confirm')).toBeNull()
    expect(actions.unassign).not.toHaveBeenCalled()
  })

  it('keeps toolbar focus navigation and resets unavailable tools on workspace change', () => {
    const move = button('Передать')
    act(() => move.focus())
    act(() => move.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true })))
    expect(document.activeElement).toBe(button('Закрепить'))
    act(() => move.click())
    act(() => root.render(<Harness workspace="day" />))
    expect(activeToolId()).toBe(SELECT_TOOL)
    expect(host.querySelector('button[aria-label="Передать"]')).toBeNull()
  })
})
