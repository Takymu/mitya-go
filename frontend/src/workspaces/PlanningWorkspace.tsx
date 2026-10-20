import { StatusLegend } from '../components/Simulation'
import { TimeCursor } from '../map/TimeCursor'
import { countStatuses } from '../map/useCursorStates'
import type { WorkspaceLayout } from '../shell/EditorShell'
import { useEditor } from '../shell/editor-context'
import { ToolBar } from '../tools/ToolBar'

export const PlanningWorkspace: WorkspaceLayout = {
  Strip: TimeCursor,
  MapOverlay: PlanningMapOverlay,
}

function PlanningMapOverlay() {
  const { at, cursor } = useEditor()

  return (
    <>
      <ToolBar />
      {at !== null && cursor !== null && <StatusLegend cursor={{ time: at, counts: countStatuses(cursor.engineers) }} active={null} />}
    </>
  )
}
