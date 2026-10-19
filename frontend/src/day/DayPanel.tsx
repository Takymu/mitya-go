import { EventsPanel } from '../components/Simulation'
import { useEditor } from '../shell/editor-context'

export function DayPanel() {
  const { sim, view, review } = useEditor()
  if (!view.workspacePlan || !view.workspaceScenario) {
    return null
  }

  return <EventsPanel sim={sim} view={view.simView} plan={view.workspacePlan} scenario={view.workspaceScenario} reviewing={review !== null} />
}
