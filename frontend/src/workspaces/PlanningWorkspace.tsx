import { TimeCursor } from '../map/TimeCursor'
import type { WorkspaceLayout } from '../shell/EditorShell'
import { ToolBar } from '../tools/ToolBar'

export const PlanningWorkspace: WorkspaceLayout = {
  Strip: TimeCursor,
  MapOverlay: ToolBar,
}
