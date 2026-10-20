import { StatusLegend } from '../components/Simulation'
import { DayBar } from '../day/DayBar'
import type { WorkspaceLayout } from '../shell/EditorShell'
import { useEditor } from '../shell/editor-context'
import { ToolBar } from '../tools/ToolBar'

export const DayWorkspace: WorkspaceLayout = {
  Strip: DayBar,
  MapOverlay: DayMapOverlay,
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
