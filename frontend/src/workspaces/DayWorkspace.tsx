import { StatusLegend } from '../components/Simulation'
import { DayBar } from '../day/DayBar'
import { DayPanel } from '../day/DayPanel'
import { useT } from '../i18n/I18nProvider'
import { Inspector } from '../inspector/Inspector'
import type { WorkspaceLayout } from '../shell/EditorShell'
import { useEditor } from '../shell/editor-context'
import { ToolBar } from '../tools/ToolBar'
import { ScheduleDock } from './ScheduleDock'
import './workspaces.css'

export const DayWorkspace: WorkspaceLayout = {
  Strip: DayBar,
  MapOverlay: DayMapOverlay,
  Dock: ScheduleDock,
  Right: DayRight,
}

function DayMapOverlay() {
  const { view } = useEditor()
  const { simView } = view

  return (
    <>
      <ToolBar />
      {view.simMode && (
        <StatusLegend states={simView.states} active={simView.statusFilter} onPick={(status) => simView.setStatusFilter(simView.statusFilter === status ? null : status)} />
      )}
    </>
  )
}

function DayRight() {
  const t = useT()

  return <Inspector first={{ id: 'events', title: t('ui.shell.inspector.events'), content: <DayPanel /> }} />
}
