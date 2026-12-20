import { createElement, useEffect, useRef } from 'react'
import { TriangleAlert } from 'lucide-react'

import { useCommand } from '../commands/registry'
import { useT } from '../i18n/I18nProvider'
import { useEditor } from '../shell/editor-context'
import { SELECT_TOOL, setActiveTool, useActiveTool, useRegisterTool } from '../tools/registry'

export const EMERGENCY_TOOL = 'emergency'

const HOTKEY = 'KeyE'

const ICON = createElement(TriangleAlert, { className: 'tl-icon', 'aria-hidden': true })

export function setEmergencyTool(on: boolean): void {
  setActiveTool(on ? EMERGENCY_TOOL : SELECT_TOOL)
}

export function useEmergencyTool(enabled: boolean): boolean {
  const { sim, view } = useEditor()
  const { simView, workspaceScenario } = view
  const t = useT()
  const active = useActiveTool()?.id === EMERGENCY_TOOL
  const wasActive = useRef(false)
  const placed = useRef(false)
  const title = t('ui.day.tool.emergency')

  useRegisterTool({
    id: EMERGENCY_TOOL,
    icon: ICON,
    title,
    status: t('ui.day.tool.emergency-status'),
    hotkey: HOTKEY,
    workspaces: enabled ? ['day'] : [],
    cursor: 'crosshair',
    onMapClick: (point) => {
      if (sim.busy || !workspaceScenario) {
        return
      }
      placed.current = true
      simView.setPicked([point.lat, point.lon])
      simView.setForm('urgent_order')
      setActiveTool(SELECT_TOOL)
    },
  })
  useCommand({ id: `tool.${EMERGENCY_TOOL}`, title, hotkey: HOTKEY, enabled: enabled && !sim.busy, run: () => setEmergencyTool(!active) })
  useCommand({
    id: `tool.${EMERGENCY_TOOL}.cancel`,
    title: t('ui.common.cancel'),
    hotkey: 'Escape',
    enabled: simView.form === 'urgent_order',
    run: () => {
      simView.setForm(null)
      simView.setPicked(null)
      setActiveTool(SELECT_TOOL)
    },
  })

  useEffect(() => {
    if (active) {
      wasActive.current = true
      placed.current = false
    } else if (wasActive.current && !placed.current && simView.form === 'urgent_order') {
      simView.setForm(null)
      simView.setPicked(null)
    }
    if (!active) {
      wasActive.current = false
      placed.current = false
    }
  }, [active, simView.form, simView.setForm, simView.setPicked])

  useEffect(() => () => setActiveTool(SELECT_TOOL), [])

  return active
}
