import { createElement, useSyncExternalStore } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { ArrowRightLeft, MapPinOff, MousePointer2, Pin, Ruler, type LucideIcon } from 'lucide-react'

import { registerCommand } from '../commands/registry'
import type { MapColors } from '../colors'
import type { AssignResult } from '../components/useJobCandidates'
import type { Translator } from '../i18n/i18n'
import type { SlotProps, Workspace } from '../slots/types'
import { addRulerPoint, settleRuler } from './ruler-store'
import { SELECT_TOOL, setActiveTool, toggleActiveTool, type Tool } from './registry'

export const MOVE_TOOL = 'move'
export const PIN_TOOL = 'pin'
export const UNASSIGN_TOOL = 'unassign'
export const RULER_TOOL = 'ruler'
export const BUILTIN_ORDER = [SELECT_TOOL, MOVE_TOOL, PIN_TOOL, UNASSIGN_TOOL, RULER_TOOL]

const EVERYWHERE: Workspace[] = ['planning', 'day']
const PLANNING: Workspace[] = ['planning']

export interface ToolNote {
  text: string
  error: boolean
  undo?: boolean
}

export interface ToolEdit {
  orderId: string
  engineerId: string | null
}

export interface ToolMarks {
  moving: string | null
  pending: ToolEdit | null
  note: ToolNote | null
}

export interface ToolActions {
  t: Translator
  colors: Pick<MapColors, 'ink' | 'surface'>
  engineerOf: (orderId: string) => string | null
  selectOrder: (orderId: string | null) => void
  selectEngineer: (engineerId: string | null) => void
  assign: (orderId: string, engineerId: string | null, position: number | 'best') => Promise<AssignResult>
  unassign: (orderId: string) => Promise<AssignResult>
  togglePinned: (orderId: string) => void
}

const NO_MARKS: ToolMarks = { moving: null, pending: null, note: null }
const listeners = new Set<() => void>()
let marks = NO_MARKS

export function builtinTools(actions: ToolActions): Tool[] {
  const { t, colors } = actions

  return [
    { id: SELECT_TOOL, icon: glyph(MousePointer2), title: t('ui.map.tool.select'), status: t('ui.map.tool.select.status'), hotkey: 'KeyV', workspaces: EVERYWHERE, cursor: '' },
    {
      id: MOVE_TOOL,
      icon: glyph(ArrowRightLeft),
      title: t('ui.map.tool.move'), status: t('ui.map.tool.move.status'),
      hotkey: 'KeyM',
      workspaces: PLANNING,
      cursor: toolCursor(ArrowRightLeft, colors),
      onOrderClick: (orderId, context) => pickOrDrop(orderId, context, actions),
      onEngineerClick: (engineerId, context) => moveTo(engineerId, context, actions),
    },
    {
      id: PIN_TOOL,
      icon: glyph(Pin),
      title: t('ui.map.tool.pin'), status: t('ui.map.tool.pin.status'),
      hotkey: 'KeyP',
      workspaces: PLANNING,
      cursor: toolCursor(Pin, colors),
      onOrderClick: (orderId) => {
        actions.selectOrder(orderId)
        actions.togglePinned(orderId)
      },
    },
    {
      id: UNASSIGN_TOOL,
      icon: glyph(MapPinOff),
      title: t('ui.map.tool.unassign'), status: t('ui.map.tool.unassign.status'),
      hotkey: 'KeyU',
      workspaces: PLANNING,
      cursor: toolCursor(MapPinOff, colors),
      onOrderClick: (orderId) => {
        actions.selectOrder(orderId)
        setMarks({ pending: { orderId, engineerId: null }, note: null })
      },
    },
    {
      id: RULER_TOOL,
      icon: glyph(Ruler),
      title: t('ui.map.tool.ruler'), status: t('ui.map.tool.ruler.status'),
      hotkey: 'KeyR',
      workspaces: EVERYWHERE,
      cursor: 'crosshair',
      onMapClick: addRulerPoint,
    },
  ]
}

export function registerToolHotkeys(tools: Tool[]): () => void {
  const releases = tools
    .filter((tool) => tool.hotkey !== undefined)
    .map((tool) => registerCommand({ id: `tool.${tool.id}`, title: tool.title, hotkey: tool.hotkey, run: () => toggleActiveTool(tool.id) }))

  return () => releases.forEach((release) => release())
}

export function keepActiveIn(tools: Tool[], activeId: string): void {
  if (activeId !== SELECT_TOOL && tools.length > 0 && !tools.some((tool) => tool.id === activeId)) {
    setActiveTool(SELECT_TOOL)
  }
}

export function hotkeyLabel(hotkey: string): string {
  return hotkey.replace(/^(Key|Digit)/, '')
}

export function useToolMarks(): ToolMarks {
  return useSyncExternalStore(subscribe, currentMarks, currentMarks)
}

export function currentMarks(): ToolMarks {
  return marks
}

export function clearNote(): void {
  setMarks({ note: null })
}

export function resetMarks(): void {
  settleRuler()
  setMarks(NO_MARKS)
}

export function cancelToolEdit(): void {
  setMarks({ pending: null })
}

export async function confirmToolEdit(actions: ToolActions): Promise<void> {
  const edit = marks.pending
  if (edit === null) {
    return
  }
  setMarks({ pending: null, note: stateNote(actions.t('ui.map.note.saving')) })
  const { orderId, engineerId } = edit
  const result = engineerId === null ? actions.unassign(orderId) : actions.assign(orderId, engineerId, 'best')
  await report(result, actions.t(engineerId === null ? 'ui.map.note.unassigned' : 'ui.map.note.moved', { order: orderId }))
}

export function pickedOrder(context: SlotProps): string | null {
  return marks.moving !== null && context.selection.orders.includes(marks.moving) ? marks.moving : null
}

function pickOrDrop(orderId: string, context: SlotProps, actions: ToolActions): void {
  const picked = pickedOrder(context)
  const target = actions.engineerOf(orderId)
  if (picked !== null && target !== null && target !== actions.engineerOf(picked)) {
    moveTo(target, context, actions)
    return
  }

  actions.selectOrder(orderId)
  setMarks({ moving: orderId, pending: null, note: stateNote(actions.t('ui.map.note.moving', { order: orderId })) })
}

function moveTo(engineerId: string, context: SlotProps, actions: ToolActions): void {
  const orderId = pickedOrder(context)
  if (orderId === null) {
    setMarks({ moving: null, pending: null })
    actions.selectEngineer(engineerId)
    return
  }

  setMarks({ pending: { orderId, engineerId } })
}

async function report(edit: Promise<AssignResult>, done: string): Promise<void> {
  const result = await edit
  setMarks(result.ok ? { moving: null, note: { ...stateNote(done), undo: true } } : { note: { text: result.text, error: true } })
}

function stateNote(text: string): ToolNote {
  return { text, error: false }
}

function setMarks(change: Partial<ToolMarks>): void {
  marks = { ...marks, ...change }
  for (const listener of listeners) {
    listener()
  }
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

function toolCursor(icon: LucideIcon, { ink, surface }: ToolActions['colors']): string {
  const svg = renderToStaticMarkup(createElement(icon, { width: 28, height: 28, color: ink, fill: surface, strokeWidth: 2 }))
  return `url("data:image/svg+xml,${encodeURIComponent(svg)}") 2 2, pointer`
}

function glyph(icon: LucideIcon) {
  return createElement(icon, { className: 'tl-icon', 'aria-hidden': true })
}
