import { StatusLegend } from '../components/Simulation'
import { DayBar } from '../day/DayBar'
import { useDayMode } from '../day/day-mode'
import { realEngineerStates } from '../day/real-day'
import { useRealDay } from '../day/use-real-day'
import { useCursorStates, countStatuses } from '../map/useCursorStates'
import type { WorkspaceLayout } from '../shell/EditorShell'
import { useEditor } from '../shell/editor-context'
import { ToolBar } from '../tools/ToolBar'

export const DayWorkspace: WorkspaceLayout = {
  Strip: DayBar,
  MapOverlay: DayMapOverlay,
}

function DayMapOverlay() {
  const { view, kernel, kernelDay, sim } = useEditor()
  const dayMode = useDayMode(kernel)
  const real = useRealDay()
  const cursor = useCursorStates(sim.clock)
  const { simView } = view
  const execution = kernelDay && dayMode === 'execution'
  const realStates = execution && real.state === 'ready' && real.day !== null ? Object.values(realEngineerStates(real.day, real.field, view.workspacePlan?.routes, real.planned)) : []

  return (
    <>
      <ToolBar />
      {view.simMode && !execution && (
        <StatusLegend states={simView.states} active={simView.statusFilter} onPick={(status) => simView.setStatusFilter(simView.statusFilter === status ? null : status)} />
      )}
      {!view.simMode && !execution && cursor !== null && <StatusLegend cursor={{ time: sim.clock, counts: countStatuses(cursor.engineers) }} active={null} />}
      {execution && realStates.length > 0 && <StatusLegend states={realStates} active={null} />}
    </>
  )
}
