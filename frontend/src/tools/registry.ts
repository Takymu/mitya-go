import { useEffect, useMemo, useRef, useSyncExternalStore, type MutableRefObject, type ReactNode } from 'react'
import { registerCommand } from '../commands/registry'
import { activePlugins } from '../slots/registry'
import { useSlotContext } from '../slots/Slot'
import type { SlotProps, Workspace } from '../slots/types'

export interface MapPoint {
  lat: number
  lon: number
}

export interface Tool {
  id: string
  icon: ReactNode
  title: string
  status?: string
  hotkey?: string
  workspaces: Workspace[]
  cursor: string
  onMapClick?: (point: MapPoint, context: SlotProps) => void
  onOrderClick?: (orderId: string, context: SlotProps) => void
  onEngineerClick?: (engineerId: string, context: SlotProps) => void
}

interface ToolState {
  tools: Tool[]
  active: string
}

export const SELECT_TOOL = 'select'
const ESCAPE_COMMAND = 'tool.escape'

const tools = new Map<string, Tool>()
const listeners = new Set<() => void>()
let state: ToolState = { tools: [], active: SELECT_TOOL }
let releaseEscape: (() => void) | null = null

export function registerTool(tool: Tool): () => void {
  tools.delete(tool.id)
  tools.set(tool.id, tool)
  changed(state.active)

  return () => {
    if (tools.get(tool.id) !== tool) {
      return
    }
    tools.delete(tool.id)
    if (state.active === tool.id) {
      setActiveTool(SELECT_TOOL)
      return
    }
    changed(state.active)
  }
}

export function useRegisterTool(tool: Tool): void {
  const latest = useRef(tool)
  const { id, title, status, hotkey, cursor } = tool
  const workspaces = tool.workspaces.join(' ')
  const clicks = [tool.onMapClick, tool.onOrderClick, tool.onEngineerClick].map(Boolean).join(' ')

  useEffect(() => {
    latest.current = tool
  })

  useEffect(() => registerTool(callingLatest(latest)), [id, title, status, hotkey, cursor, workspaces, clicks])
}

export function useTools(workspace: Workspace): Tool[] {
  const { tools: registered } = useToolState()
  const plugin = usePluginTools()

  return useMemo(
    () => uniqueById([...registered, ...plugin]).filter((tool) => tool.workspaces.includes(workspace)),
    [registered, plugin, workspace],
  )
}

export function useActiveTool(): Tool | null {
  const { tools: registered, active } = useToolState()
  const plugin = usePluginTools()

  return [...registered, ...plugin].find((tool) => tool.id === active) ?? null
}

export function setActiveTool(id: string): void {
  if (state.active === id) {
    return
  }
  if (id === SELECT_TOOL) {
    releaseEscape?.()
    releaseEscape = null
  } else if (releaseEscape === null) {
    releaseEscape = registerCommand({
      id: ESCAPE_COMMAND,
      title: tools.get(SELECT_TOOL)?.title ?? SELECT_TOOL,
      hotkey: 'Escape',
      run: () => setActiveTool(SELECT_TOOL),
    })
  }

  changed(id)
}

export function toggleActiveTool(id: string): void {
  setActiveTool(state.active === id ? SELECT_TOOL : id)
}

export function activeToolId(): string {
  return state.active
}

function changed(active: string) {
  state = { tools: [...tools.values()], active }
  for (const listener of listeners) {
    listener()
  }
}

function useToolState(): ToolState {
  return useSyncExternalStore(subscribe, currentState, currentState)
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

function currentState(): ToolState {
  return state
}

function callingLatest(latest: MutableRefObject<Tool>): Tool {
  const tool = latest.current

  return {
    ...tool,
    onMapClick: tool.onMapClick && ((point, context) => latest.current.onMapClick?.(point, context)),
    onOrderClick: tool.onOrderClick && ((orderId, context) => latest.current.onOrderClick?.(orderId, context)),
    onEngineerClick:
      tool.onEngineerClick && ((engineerId, context) => latest.current.onEngineerClick?.(engineerId, context)),
  }
}

function usePluginTools(): Tool[] {
  const { kernel, plugins } = useSlotContext()
  return useMemo(() => activePlugins(kernel, plugins).flatMap((plugin) => plugin.tools ?? []), [kernel, plugins])
}

function uniqueById(list: Tool[]): Tool[] {
  return list.filter((tool, index) => list.findIndex((other) => other.id === tool.id) === index)
}
