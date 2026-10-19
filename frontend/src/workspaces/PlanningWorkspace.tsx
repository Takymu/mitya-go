import { useState } from 'react'

import { useT } from '../i18n/I18nProvider'
import { Inspector } from '../inspector/Inspector'
import { TimeCursor } from '../map/TimeCursor'
import type { WorkspaceLayout } from '../shell/EditorShell'
import { useEditor } from '../shell/editor-context'
import { activePlugins } from '../slots/registry'
import { PluginBoundary, useSlotContext } from '../slots/Slot'
import { ToolBar } from '../tools/ToolBar'
import { ScheduleDock } from './ScheduleDock'
import './workspaces.css'

export const PlanningWorkspace: WorkspaceLayout = {
  Strip: TimeCursor,
  MapOverlay: ToolBar,
  Dock: PlanningDock,
  Right: PlanningRight,
}

const SCHEDULE_TAB = 'schedule'

function PlanningRight() {
  return <Inspector />
}

function PlanningDock() {
  const { kernel } = useEditor()
  const { props, plugins } = useSlotContext()
  const t = useT()
  const [tabId, setTabId] = useState(SCHEDULE_TAB)
  const panels = activePlugins(kernel, plugins).flatMap((plugin) => (plugin.panels ?? []).map((panel) => ({ ...panel, pluginId: plugin.id })))
  const active = panels.find((panel) => `${panel.pluginId}.${panel.id}` === tabId)
  if (panels.length === 0) {
    return <ScheduleDock />
  }

  return (
    <div className="ws-dock-tabs">
      <div className="ws-tabs" role="tablist">
        <button type="button" role="tab" aria-selected={!active} onClick={() => setTabId(SCHEDULE_TAB)}>
          {t('ui.shell.dock.schedule')}
        </button>
        {panels.map((panel) => (
          <button key={`${panel.pluginId}.${panel.id}`} type="button" role="tab" aria-selected={panel === active} onClick={() => setTabId(`${panel.pluginId}.${panel.id}`)}>
            {t(panel.title)}
          </button>
        ))}
      </div>
      {active ? (
        <PluginBoundary key={`${active.pluginId}.${active.id}`} pluginId={active.pluginId}>
          <active.Component {...props} />
        </PluginBoundary>
      ) : (
        <ScheduleDock />
      )}
    </div>
  )
}
