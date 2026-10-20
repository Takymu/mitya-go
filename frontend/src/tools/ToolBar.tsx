import { useEffect, useMemo, useState, type KeyboardEvent } from 'react'
import { Undo2, X } from 'lucide-react'

import { runCommand, useCommandList } from '../commands/registry'

import { useMapColors } from '../colors'
import { useT } from '../i18n/I18nProvider'
import { useEditor } from '../shell/editor-context'
import { BUILTIN_ORDER, builtinTools, cancelToolEdit, clearNote, confirmToolEdit, hotkeyLabel, keepActiveIn, registerToolHotkeys, resetMarks, useToolMarks } from './builtin-tools'
import { SELECT_TOOL, toggleActiveTool, useActiveTool, useRegisterTool, useTools, type Tool } from './registry'
import './tools.css'

export function ToolBar() {
  const { workspace, plan, scenario, busy, actions, selectOrder, selectEngineer } = useEditor()
  const t = useT()
  const colors = useMapColors()
  const engineerOf = (orderId: string) => plan?.routes.find((route) => route.stops.some((stop) => stop.order_id === orderId))?.engineer_id ?? null
  const toolActions = { t, colors, engineerOf, selectOrder, selectEngineer, ...actions }
  const builtins = builtinTools(toolActions)
  for (const tool of builtins) {
    useRegisterTool(tool)
  }
  const listed = useTools(workspace)
  const tools = useMemo(() => inBuiltinOrder(listed), [listed])
  const active = useActiveTool()
  const activeId = active?.id ?? SELECT_TOOL
  const { note, pending } = useToolMarks()
  const [hovered, setHovered] = useState<Tool | null>(null)
  const [focused, setFocused] = useState<Tool | null>(null)
  const hinted = hovered ?? focused
  const hint = hinted?.hotkey ? t('ui.map.tool.hint', { title: hinted.title, key: hotkeyLabel(hinted.hotkey) }) : hinted?.title
  const canUndo = useCommandList().find((command) => command.id === 'plan.undo')?.enabled === true
  const question = pending && t(pending.engineerId === null ? 'ui.map.confirm.unassign' : 'ui.map.confirm.move', {
    order: pending.orderId,
    engineer: scenario?.engineers.find((engineer) => engineer.id === pending.engineerId)?.name ?? pending.engineerId ?? '',
  })

  useEffect(() => registerToolHotkeys(tools), [tools])
  useEffect(() => resetMarks(), [activeId])
  useEffect(() => cancelToolEdit(), [plan?.id])
  useEffect(() => keepActiveIn(tools, activeId), [tools, activeId])

  const status = question || hint || note?.text || (activeId === SELECT_TOOL ? '' : active?.status || active?.title || '')

  return (
    <>
      <div className="tl-bar">
        <div className="tl-group" role="toolbar" aria-label={t('ui.map.tools')} aria-orientation="vertical" onKeyDown={roveFocus}>
          {tools.map((tool) => (
            <ToolButton key={tool.id} tool={tool} active={tool.id === activeId} onHover={setHovered} onFocusTool={setFocused} />
          ))}
        </div>
      </div>
      {status && <div className={`tl-status${note?.error ? ' tl-error' : ''}`}>
        <p role="status">{status}</p>
        {pending && (
          <div className="tl-confirm" role="group" aria-label={question || undefined}>
            <button type="button" className={`tl-confirm-button${pending.engineerId === null ? ' tl-destructive' : ''}`} disabled={busy} onClick={() => void confirmToolEdit(toolActions)}>
              {t(pending.engineerId === null ? 'ui.map.confirm.remove' : 'ui.map.confirm.transfer')}
            </button>
            <button type="button" className="tl-confirm-button" onClick={cancelToolEdit}>{t('ui.map.confirm.cancel')}</button>
          </div>
        )}
        {!pending && note?.undo && (
          <button type="button" className="tl-confirm-button" disabled={!canUndo} onClick={() => { if (runCommand('plan.undo')) clearNote() }}>
            <Undo2 className="tl-icon" aria-hidden="true" />
            {t('ui.map.note.undo')}
          </button>
        )}
        {!pending && note && (
          <button type="button" className="tl-note-close" aria-label={t('ui.map.note.close')} onClick={clearNote}>
            <X className="tl-icon" aria-hidden="true" />
          </button>
        )}
      </div>}
    </>
  )
}

function ToolButton({ tool, active, onHover, onFocusTool }: {
  tool: Tool
  active: boolean
  onHover: (tool: Tool | null) => void
  onFocusTool: (tool: Tool | null) => void
}) {
  const key = tool.hotkey ? hotkeyLabel(tool.hotkey) : undefined

  return (
    <button
      type="button"
      className="tl-btn"
      aria-label={tool.title}
      aria-keyshortcuts={key}
      aria-pressed={active}
      tabIndex={active ? 0 : -1}
      onMouseEnter={() => onHover(tool)}
      onMouseLeave={() => onHover(null)}
      onFocus={() => onFocusTool(tool)}
      onBlur={() => onFocusTool(null)}
      onClick={() => { toggleActiveTool(tool.id); onHover(null); onFocusTool(null) }}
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

export { RulerLayer as ToolMapLayer } from './RulerLayer'
