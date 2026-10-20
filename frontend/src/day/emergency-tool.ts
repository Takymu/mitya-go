import { createElement, useCallback, useEffect, useRef, useState } from 'react'

import { api } from '../api'
import { useCommand } from '../commands/registry'
import { emergencyEvent, newOrderLocation } from '../components/SimulationEventForm'
import type { LatLon } from '../geo'
import { useT } from '../i18n/I18nProvider'
import { useEditor } from '../shell/editor-context'
import { hhmm } from '../time'
import { SELECT_TOOL, setActiveTool, useActiveTool, useRegisterTool } from '../tools/registry'
import type { WorkType } from '../types'

export const EMERGENCY_TOOL = 'emergency'

const HOTKEY = 'KeyE'

const ICON = createElement(
  'svg',
  { viewBox: '0 0 16 16', width: 16, height: 16, 'aria-hidden': true },
  createElement('path', { d: 'M8 2.2 14.2 13H1.8z', fill: 'none', stroke: 'currentColor', strokeWidth: 1.4, strokeLinejoin: 'round' }),
  createElement('path', { d: 'M8 6.4v3.2M8 11.2v.4', stroke: 'currentColor', strokeWidth: 1.4, strokeLinecap: 'round' }),
)

export function setEmergencyTool(on: boolean): void {
  setActiveTool(on ? EMERGENCY_TOOL : SELECT_TOOL)
}

export function useEmergencyTool(enabled: boolean): boolean {
  const { sim, view } = useEditor()
  const { simView, workspaceScenario } = view
  const t = useT()
  const emergency = useEmergencyWorkType()
  const active = useActiveTool()?.id === EMERGENCY_TOOL
  const placed = useRef(false)
  const title = t('ui.day.tool.emergency')

  const place = useCallback(
    (point: LatLon) => {
      if (placed.current || sim.busy || !emergency || !workspaceScenario) {
        return
      }
      placed.current = true
      const location = newOrderLocation('SOS', workspaceScenario, '', point)
      sim.add(emergencyEvent(hhmm(Math.floor(sim.clock)), location, emergency, emergency.duration_min))
      setActiveTool(SELECT_TOOL)
    },
    [emergency, workspaceScenario, sim],
  )

  useRegisterTool({
    id: EMERGENCY_TOOL,
    icon: ICON,
    title,
    hotkey: HOTKEY,
    workspaces: enabled ? ['day'] : [],
    cursor: 'crosshair',
    onMapClick: (point) => place([point.lat, point.lon]),
  })
  useCommand({ id: `tool.${EMERGENCY_TOOL}`, title, hotkey: HOTKEY, enabled: enabled && !sim.busy, run: () => setEmergencyTool(!active) })

  useEffect(() => {
    placed.current = false
    if (active) {
      simView.setForm('urgent_order')
    } else if (simView.form === 'urgent_order') {
      simView.setForm(null)
    }
  }, [active])

  useEffect(() => {
    if (active && simView.picked) {
      place(simView.picked)
      simView.setPicked(null)
    }
  }, [active, simView.picked, place])

  useEffect(() => () => setActiveTool(SELECT_TOOL), [])

  return active
}

function useEmergencyWorkType(): WorkType | null {
  const [emergency, setEmergency] = useState<WorkType | null>(null)

  useEffect(() => {
    let current = true
    api
      .workTypes()
      .then((items) => {
        if (current) {
          setEmergency(items.find((item) => item.priority === 'urgent') ?? null)
        }
      })
      .catch(() => setEmergency(null))
    return () => {
      current = false
    }
  }, [])

  return emergency
}
