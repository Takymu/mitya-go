import { Schedule } from '../components/Schedule'
import { useEditor } from '../shell/editor-context'

export function ScheduleDock({ draggingOrder = null, onOrderDragEnd, onRefusal }: { draggingOrder?: string | null; onOrderDragEnd?: () => void; onRefusal?: (text: string) => void }) {
  const { view, map, plan, changes, busy, now, hoverPlan, review, actions } = useEditor()
  const shownPlan = view.workspacePlan ?? plan
  if (!shownPlan || !view.workspaceScenario) {
    return null
  }

  return (
    <Schedule
      dock
      scenario={view.workspaceScenario}
      plan={shownPlan}
      now={now}
      nowLabel={view.nowLabel}
      selectedOrder={map.selectedOrder}
      selectedEngineer={map.selectedEngineer}
      changed={changes.scheduleChanged}
      unavailable={changes.unavailable}
      busy={busy}
      previewing={hoverPlan !== null || review !== null}
      onSelectOrder={map.selectOrder}
      onGoToOrder={map.focusOrder}
      onSelectEngineer={map.selectEngineer}
      onHoverEngineer={map.setHoverEngineer}
      onAssign={actions.assign}
      draggingOrder={draggingOrder}
      onOrderDragEnd={onOrderDragEnd}
      onRefusal={onRefusal}
    />
  )
}
