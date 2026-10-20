import { createElement, useSyncExternalStore, type ReactNode } from 'react'

import { registerCommand } from '../commands/registry'
import type { MapColors } from '../colors'
import type { AssignResult } from '../components/useJobCandidates'
import { haversineKm } from '../geo'
import type { Translator } from '../i18n/i18n'
import type { SlotProps, Workspace } from '../slots/types'
import { SELECT_TOOL, setActiveTool, type MapPoint, type Tool } from './registry'

export const MOVE_TOOL = 'move'
export const PIN_TOOL = 'pin'
export const UNASSIGN_TOOL = 'unassign'
export const RULER_TOOL = 'ruler'
export const BUILTIN_ORDER = [SELECT_TOOL, MOVE_TOOL, PIN_TOOL, UNASSIGN_TOOL, RULER_TOOL]

const EVERYWHERE: Workspace[] = ['planning', 'day']
const PLANNING: Workspace[] = ['planning']

const ICON = {
  select: 'M4.5 2.5v12l3-3 2 4.5 2-1-2-4.3h4z',
  move: 'M2 9a1.5 1.5 0 1 0 3 0a1.5 1.5 0 1 0-3 0M6.5 9h4.5M9 7l2 2-2 2M12.6 5.5a1.9 1.9 0 1 0 3.8 0a1.9 1.9 0 1 0-3.8 0M11.5 14.5c0-2.2 1.3-3.4 3-3.4s3 1.2 3 3.4',
  pin: 'M6 2.5h6M7.5 2.5V7L5 10h8l-2.5-3V2.5M9 10v5.5',
  unassign: 'M9 16s5-4.4 5-8.5a5 5 0 1 0-10 0C4 11.6 9 16 9 16zM2.5 2.5l13 13',
  ruler: 'M2.5 12.5l10-10 3 3-10 10zM5.5 9.5 7 11M8 7l1.5 1.5M10.5 4.5 12 6',
}

export interface ToolNote {
  text: string
  error: boolean
}

export interface ToolMarks {
  moving: string | null
  ruler: MapPoint[]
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

const NO_MARKS: ToolMarks = { moving: null, ruler: [], note: null }
const listeners = new Set<() => void>()
let marks = NO_MARKS

export function builtinTools(actions: ToolActions): Tool[] {
  const { t, colors } = actions

  return [
    { id: SELECT_TOOL, icon: glyph(ICON.select), title: t('ui.map.tool.select'), hotkey: 'KeyV', workspaces: EVERYWHERE, cursor: '' },
    {
      id: MOVE_TOOL,
      icon: glyph(ICON.move),
      title: t('ui.map.tool.move'),
      hotkey: 'KeyM',
      workspaces: PLANNING,
      cursor: toolCursor(ICON.move, colors),
      onOrderClick: (orderId, context) => pickOrDrop(orderId, context, actions),
      onEngineerClick: (engineerId, context) => moveTo(engineerId, context, actions),
    },
    {
      id: PIN_TOOL,
      icon: glyph(ICON.pin),
      title: t('ui.map.tool.pin'),
      hotkey: 'KeyP',
      workspaces: PLANNING,
      cursor: toolCursor(ICON.pin, colors),
      onOrderClick: (orderId) => {
        actions.selectOrder(orderId)
        actions.togglePinned(orderId)
      },
    },
    {
      id: UNASSIGN_TOOL,
      icon: glyph(ICON.unassign),
      title: t('ui.map.tool.unassign'),
      hotkey: 'KeyU',
      workspaces: PLANNING,
      cursor: toolCursor(ICON.unassign, colors),
      onOrderClick: (orderId) => {
        actions.selectOrder(orderId)
        void report(actions.unassign(orderId), t('ui.map.note.unassigned', { order: orderId }))
      },
    },
    {
      id: RULER_TOOL,
      icon: glyph(ICON.ruler),
      title: t('ui.map.tool.ruler'),
      hotkey: 'KeyR',
      workspaces: EVERYWHERE,
      cursor: 'crosshair',
      onMapClick: (point) => setMarks({ ruler: [...marks.ruler, point] }),
    },
  ]
}

export function registerToolHotkeys(tools: Tool[]): () => void {
  const releases = tools
    .filter((tool) => tool.hotkey !== undefined)
    .map((tool) => registerCommand({ id: `tool.${tool.id}`, title: tool.title, hotkey: tool.hotkey, run: () => setActiveTool(tool.id) }))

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

export function rulerKm(points: MapPoint[]): number {
  return points.slice(1).reduce((sum, point, index) => sum + haversineKm(latLon(points[index]), latLon(point)), 0)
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
  setMarks(NO_MARKS)
}

export function pickedOrder(context: SlotProps): string | null {
  return marks.moving !== null && context.selection.orders.includes(marks.moving) ? marks.moving : null
}

function pickOrDrop(orderId: string, context: SlotProps, actions: ToolActions): void {
  const picked = pickedOrder(context)
  const target = actions.engineerOf(orderId)
  if (picked !== null && target !== null && target !== actions.engineerOf(picked)) {
    void moveTo(target, context, actions)
    return
  }

  actions.selectOrder(orderId)
  setMarks({ moving: orderId, note: stateNote(actions.t('ui.map.note.moving', { order: orderId })) })
}

async function moveTo(engineerId: string, context: SlotProps, actions: ToolActions): Promise<void> {
  const orderId = pickedOrder(context)
  if (orderId === null) {
    setMarks({ moving: null })
    actions.selectEngineer(engineerId)
    return
  }

  await report(actions.assign(orderId, engineerId, 'best'), actions.t('ui.map.note.moved', { order: orderId }))
}

async function report(edit: Promise<AssignResult>, done: string): Promise<void> {
  const result = await edit
  setMarks(result.ok ? { moving: null, note: stateNote(done) } : { note: { text: result.text, error: true } })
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

function latLon(point: MapPoint): [number, number] {
  return [point.lat, point.lon]
}

function toolCursor(path: string, { ink, surface }: ToolActions['colors']): string {
  const arrow = `<path d="M2 2v15l4-4 2.6 5.6 2.4-1.1L8.4 12H14z" fill="${surface}" stroke="${ink}" stroke-width="1.2" stroke-linejoin="round"/>`
  const badge = `<g transform="translate(12 12) scale(.85)" fill="none" stroke-linecap="round" stroke-linejoin="round"><path d="${path}" stroke="${surface}" stroke-width="4.5"/><path d="${path}" stroke="${ink}" stroke-width="1.8"/></g>`
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="28" height="28" viewBox="0 0 28 28">${arrow}${badge}</svg>`

  return `url("data:image/svg+xml,${encodeURIComponent(svg)}") 2 2, pointer`
}

function glyph(path: string): ReactNode {
  return createElement('svg', { className: 'tl-icon', viewBox: '0 0 18 18', 'aria-hidden': true }, createElement('path', { d: path }))
}
