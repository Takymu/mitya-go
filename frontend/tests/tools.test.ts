import { createElement } from 'react'
import { renderToString } from 'react-dom/server'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { AssignResult } from '../src/components/useJobCandidates'
import {
  builtinTools,
  cancelToolEdit,
  confirmToolEdit,
  PIN_TOOL,
  currentMarks,
  hotkeyLabel,
  keepActiveIn,
  MOVE_TOOL,
  registerToolHotkeys,
  resetMarks,
  RULER_TOOL,
  UNASSIGN_TOOL,
  type ToolActions,
} from '../src/tools/builtin-tools'
import type { SlotProps } from '../src/slots/types'
import { currentRuler, resetRuler, rulerKm } from '../src/tools/ruler-store'
import { registerTool, SELECT_TOOL, setActiveTool, useActiveTool, useTools, type Tool } from '../src/tools/registry'

const NO_PROPS: SlotProps = { dayId: null, planId: null, planVersion: null, selection: { orders: [], engineers: [] }, at: null, workspace: 'planning' }

function selecting(orderId: string): SlotProps {
  return { ...NO_PROPS, selection: { orders: [orderId], engineers: [] } }
}

const cleanups: (() => void)[] = []
const ROUTES: Record<string, string> = { 'V-001': 'E-01', 'V-007': 'E-05', 'V-008': 'E-01' }

function fakeActions(assign: ToolActions['assign'] = vi.fn(async () => ({ ok: true, text: '' }))): ToolActions {
  return {
    t: (key, params) => (params ? `${String(key)} ${Object.values(params).join(' ')}` : String(key)),
    colors: { ink: '#000000', surface: '#ffffff' },
    engineerOf: (orderId) => ROUTES[orderId] ?? null,
    selectOrder: vi.fn(),
    selectEngineer: vi.fn(),
    assign,
    unassign: vi.fn(async () => ({ ok: true, text: '' })),
    togglePinned: vi.fn(),
  }
}

function install(actions: ToolActions): Tool[] {
  const tools = builtinTools(actions)
  cleanups.push(...tools.map(registerTool), registerToolHotkeys(tools))
  return tools
}

function tool(tools: Tool[], id: string): Tool {
  return tools.find((candidate) => candidate.id === id) as Tool
}

function press(code: string, key: string) {
  const event = new Event('keydown', { cancelable: true })
  Object.defineProperties(event, {
    code: { value: code },
    key: { value: key },
    ctrlKey: { value: false },
    metaKey: { value: false },
    altKey: { value: false },
    shiftKey: { value: false },
    target: { value: { tagName: 'BODY' } },
  })
  window.dispatchEvent(event)
}

const activeId = () => renderToString(createElement(() => useActiveTool()?.id ?? 'none'))

beforeEach(() => {
  vi.stubGlobal('window', new EventTarget())
})

afterEach(() => {
  setActiveTool(SELECT_TOOL)
  resetMarks()
  resetRuler()
  for (const cleanup of cleanups.splice(0)) {
    cleanup()
  }
  vi.unstubAllGlobals()
})

describe('built-in tools', () => {
  it('switch by the physical key, so they work in the Russian layout', () => {
    install(fakeActions())

    press('KeyM', 'ь')
    const afterMove = activeId()
    press('KeyR', 'к')

    expect(afterMove).toBe(MOVE_TOOL)
    expect(activeId()).toBe(RULER_TOOL)
    expect(hotkeyLabel('KeyR')).toBe('R')
  })

  it('go back to Select on Esc', () => {
    install(fakeActions())

    press('KeyU', 'г')
    press('Escape', 'Escape')

    expect(activeId()).toBe(SELECT_TOOL)
  })

  it('show only the tools of the current workspace', () => {
    install(fakeActions())
    const ids = (workspace: 'planning' | 'day') =>
      renderToString(createElement(() => useTools(workspace).map((entry) => entry.id).join(' ')))

    expect(ids('planning')).toBe('select move pin unassign ruler')
    expect(ids('day')).toBe('select ruler')
  })

  it('move an order only after a second click on an engineer', async () => {
    const assign = vi.fn(async (): Promise<AssignResult> => ({ ok: true, text: '' }))
    const actions = fakeActions(assign)
    const move = tool(install(actions), MOVE_TOOL)

    move.onOrderClick?.('V-001', NO_PROPS)
    expect(assign).not.toHaveBeenCalled()
    expect(actions.selectOrder).toHaveBeenCalledWith('V-001')

    move.onEngineerClick?.('E-03', selecting('V-001'))
    expect(assign).not.toHaveBeenCalled()
    await confirmToolEdit(actions)
    await vi.waitFor(() => expect(currentMarks().moving).toBeNull())

    expect(assign).toHaveBeenCalledWith('V-001', 'E-03', 'best')
  })

  it('keep the order picked and show the server reason when the move fails', async () => {
    const actions = fakeActions(async () => ({ ok: false, text: 'Нет навыка' }))
    const move = tool(install(actions), MOVE_TOOL)

    move.onOrderClick?.('V-001', NO_PROPS)
    move.onEngineerClick?.('E-03', selecting('V-001'))
    await confirmToolEdit(actions)
    await vi.waitFor(() => expect(currentMarks().note).toEqual({ text: 'Нет навыка', error: true }))

    expect(currentMarks().moving).toBe('V-001')
  })

  it('forget the picked order once the dispatcher selects another one', async () => {
    const assign = vi.fn(async (): Promise<AssignResult> => ({ ok: true, text: '' }))
    const actions = fakeActions(assign)
    const move = tool(install(actions), MOVE_TOOL)

    move.onOrderClick?.('V-001', NO_PROPS)
    move.onEngineerClick?.('E-03', selecting('V-002'))
    await Promise.resolve()

    expect(assign).not.toHaveBeenCalled()
    expect(actions.selectEngineer).toHaveBeenCalledWith('E-03')
  })

  it('drop the picked order on a visit of another engineer', async () => {
    const assign = vi.fn(async (): Promise<AssignResult> => ({ ok: true, text: '' }))
    const actions = fakeActions(assign)
    const move = tool(install(actions), MOVE_TOOL)

    move.onOrderClick?.('V-001', NO_PROPS)
    move.onOrderClick?.('V-008', selecting('V-001'))
    expect(assign).not.toHaveBeenCalled()
    expect(currentMarks().moving).toBe('V-008')

    move.onOrderClick?.('V-007', selecting('V-008'))
    expect(assign).not.toHaveBeenCalled()
    await confirmToolEdit(actions)
    await vi.waitFor(() => expect(currentMarks().moving).toBeNull())

    expect(assign).toHaveBeenCalledWith('V-008', 'E-05', 'best')
    expect(currentMarks().note).toEqual({ text: 'ui.map.note.moved V-008', error: false, undo: true })
  })

  it('select the removed order and name it in the note', async () => {
    const actions = fakeActions()
    const unassign = tool(install(actions), UNASSIGN_TOOL)

    unassign.onOrderClick?.('V-031', NO_PROPS)
    expect(actions.unassign).not.toHaveBeenCalled()
    await confirmToolEdit(actions)
    await vi.waitFor(() => expect(currentMarks().note).toEqual({ text: 'ui.map.note.unassigned V-031', error: false, undo: true }))

    expect(actions.selectOrder).toHaveBeenCalledWith('V-031')
    expect(actions.unassign).toHaveBeenCalledWith('V-031')
  })

  it('cancels a pending edit without changing the plan', async () => {
    const actions = fakeActions()
    const move = tool(install(actions), MOVE_TOOL)
    move.onOrderClick?.('V-001', NO_PROPS)
    move.onEngineerClick?.('E-03', selecting('V-001'))

    cancelToolEdit()
    await confirmToolEdit(actions)

    expect(actions.assign).not.toHaveBeenCalled()
    expect(currentMarks().moving).toBe('V-001')
    expect(currentMarks().pending).toBeNull()
  })

  it('toggles pinning on each click', () => {
    const pinned = new Set<string>()
    const actions = fakeActions()
    actions.togglePinned = (orderId) => pinned.has(orderId) ? void pinned.delete(orderId) : void pinned.add(orderId)
    const pin = tool(install(actions), PIN_TOOL)

    pin.onOrderClick?.('V-001', NO_PROPS)
    expect(pinned.has('V-001')).toBe(true)
    pin.onOrderClick?.('V-001', NO_PROPS)
    expect(pinned.has('V-001')).toBe(false)
  })

  it('give every editing tool its own cursor', () => {
    const tools = install(fakeActions())
    const cursors = tools.map((entry) => entry.cursor)

    expect(new Set(cursors).size).toBe(tools.length)
    expect(cursors.filter((cursor) => cursor.startsWith('url('))).toHaveLength(3)
  })

  it('fall back to Select when the active tool is not in this workspace', () => {
    const emergency: Tool = { id: 'emergency', icon: null, title: 'Emergency', workspaces: ['day'], cursor: 'crosshair' }
    cleanups.push(registerTool(emergency))
    setActiveTool('emergency')
    const planning = tool(install(fakeActions()), SELECT_TOOL)

    keepActiveIn([planning], 'emergency')

    expect(activeId()).toBe(SELECT_TOOL)
  })

  it('keep a tool that belongs to this workspace', () => {
    const tools = install(fakeActions())
    setActiveTool(RULER_TOOL)

    keepActiveIn(tools, RULER_TOOL)

    expect(activeId()).toBe(RULER_TOOL)
  })

  it('sum the ruler legs in kilometers', () => {
    const ruler = tool(install(fakeActions()), RULER_TOOL)

    ruler.onMapClick?.({ lat: 55.75, lon: 37.6 }, NO_PROPS)
    ruler.onMapClick?.({ lat: 55.76, lon: 37.6 }, NO_PROPS)
    ruler.onMapClick?.({ lat: 55.77, lon: 37.6 }, NO_PROPS)

    expect(currentRuler().draft?.points).toHaveLength(3)
    expect(rulerKm(currentRuler().draft!.points)).toBeCloseTo(2.22, 2)
  })
})
