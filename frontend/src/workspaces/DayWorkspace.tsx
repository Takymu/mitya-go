import { StatusLegend } from '../components/Simulation'
import { DayBar } from '../day/DayBar'
import { useDayMode } from '../day/day-mode'
import { realEngineerStates } from '../day/real-day'
import { useRealDay } from '../day/use-real-day'
import type { WorkspaceLayout } from '../shell/EditorShell'
import { useEditor } from '../shell/editor-context'
import { ToolBar } from '../tools/ToolBar'

export const DayWorkspace: WorkspaceLayout = {
  Strip: DayBar,
  MapOverlay: DayMapOverlay,
}

function DayMapOverlay() {
  const { view, kernel, kernelDay } = useEditor()
  const dayMode = useDayMode(kernel)
  const real = useRealDay()
  const { simView } = view
  const execution = kernelDay && dayMode === 'execution'
  const realStates = execution && real.state === 'ready' && real.day !== null ? Object.values(realEngineerStates(real.day, real.field)) : []

  return (
    <>
      <ToolBar />
      {view.simMode && !execution && (
        <StatusLegend states={simView.states} active={simView.statusFilter} onPick={(status) => simView.setStatusFilter(simView.statusFilter === status ? null : status)} />
      )}
      {execution && realStates.length > 0 && <StatusLegend states={realStates} active={null} />}
    </>
  )
}
