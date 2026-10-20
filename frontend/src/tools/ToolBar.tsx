import { useEffect, useMemo, type KeyboardEvent } from 'react'
import { CircleMarker, Polyline, Tooltip } from 'react-leaflet'

import { useMapColors } from '../colors'
import { formatKm } from '../i18n/format'
import { useT } from '../i18n/I18nProvider'
import { useEditor } from '../shell/editor-context'
import { BUILTIN_ORDER, builtinTools, clearNote, hotkeyLabel, keepActiveIn, registerToolHotkeys, resetMarks, rulerKm, useToolMarks } from './builtin-tools'
import { SELECT_TOOL, setActiveTool, useActiveTool, useRegisterTool, useTools, type Tool } from './registry'
import './tools.css'

export function ToolBar() {
  const { workspace, plan, actions, selectOrder, selectEngineer } = useEditor()
  const t = useT()
  const colors = useMapColors()
  const engineerOf = (orderId: string) => plan?.routes.find((route) => route.stops.some((stop) => stop.order_id === orderId))?.engineer_id ?? null
  const builtins = builtinTools({ t, colors, engineerOf, selectOrder, selectEngineer, ...actions })
  for (const tool of builtins) {
    useRegisterTool(tool)
  }
  const listed = useTools(workspace)
  const tools = useMemo(() => inBuiltinOrder(listed), [listed])
  const activeId = useActiveTool()?.id ?? SELECT_TOOL
  const { note } = useToolMarks()

  useEffect(() => registerToolHotkeys(tools), [tools])
  useEffect(() => resetMarks(), [activeId])
  useEffect(() => keepActiveIn(tools, activeId), [tools, activeId])

  return (
    <div className="tl-bar">
      <div className="tl-group" role="toolbar" aria-label={t('ui.map.tools')} aria-orientation="vertical" onKeyDown={roveFocus}>
        {tools.map((tool) => (
          <ToolButton key={tool.id} tool={tool} active={tool.id === activeId} />
        ))}
      </div>
      <div className={note ? `tl-note${note.error ? ' tl-error' : ''}` : 'tl-note-idle'}>
        <p role="status">{note?.text}</p>
        {note && (
          <button type="button" className="tl-note-close" aria-label={t('ui.map.note.close')} title={t('ui.map.note.close')} onClick={clearNote}>
            <svg className="tl-icon" viewBox="0 0 18 18" aria-hidden="true">
              <path d="M5 5l8 8M13 5l-8 8" />
            </svg>
          </button>
        )}
      </div>
    </div>
  )
}

function ToolButton({ tool, active }: { tool: Tool; active: boolean }) {
  const t = useT()
  const key = tool.hotkey ? hotkeyLabel(tool.hotkey) : undefined
  const hint = key ? t('ui.map.tool.hint', { title: tool.title, key }) : tool.title

  return (
    <button
      type="button"
      className={tool.id === SELECT_TOOL ? 'tl-btn tl-default' : 'tl-btn'}
      data-hint={hint}
      aria-label={tool.title}
      aria-keyshortcuts={key}
      aria-pressed={active}
      tabIndex={active ? 0 : -1}
      onClick={() => setActiveTool(tool.id)}
    >
      {tool.icon}
    </button>
  )
}

function inBuiltinOrder(tools: Tool[]): Tool[] {
  const rank = (tool: Tool) => {
    const index = BUILTIN_ORDER.indexOf(tool.id)
    return index < 0 ? BUILTIN_ORDER.length : index
  }

  return [...tools].sort((first, second) => rank(first) - rank(second))
}

const ROVE_STEP: Record<string, number> = { ArrowDown: 1, ArrowRight: 1, ArrowUp: -1, ArrowLeft: -1 }

function roveFocus(event: KeyboardEvent<HTMLDivElement>) {
  const step = ROVE_STEP[event.key]
  if (step === undefined) {
    return
  }
  event.preventDefault()
  const buttons = [...event.currentTarget.querySelectorAll<HTMLButtonElement>('.tl-btn')]
  const at = buttons.indexOf(document.activeElement as HTMLButtonElement)
  buttons[(at + step + buttons.length) % buttons.length]?.focus()
}

export function ToolMapLayer() {
  const { ruler } = useToolMarks()
  const colors = useMapColors()
  if (ruler.length === 0) {
    return null
  }
  const points = ruler.map((point): [number, number] => [point.lat, point.lon])
  const style = { color: colors.ink, weight: 2 }

  return (
    <>
      <Polyline positions={points} pathOptions={{ ...style, dashArray: '6 5' }} interactive={false} />
      {points.map((point, index) => (
        <CircleMarker key={index} center={point} radius={4} pathOptions={{ ...style, fillColor: colors.surface, fillOpacity: 1 }} interactive={false}>
          {index === points.length - 1 && (
            <Tooltip permanent direction="right" offset={[8, 0]} className="tl-ruler">
              {formatKm(rulerKm(ruler), 1)}
            </Tooltip>
          )}
        </CircleMarker>
      ))}
    </>
  )
}
