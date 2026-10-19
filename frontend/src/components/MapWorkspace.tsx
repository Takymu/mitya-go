import type { EventRecord, EventReview } from '../derive'
import type { Simulation } from '../sim'
import type { MapMode, Plan, PlanGeometry, RunningJob, Scenario } from '../types'
import type { useMapInteraction } from '../useMapInteraction'
import type { WorkspaceView } from '../useWorkspaceView'
import { EngineerList } from './EngineerList'
import { JobPanel, type AssignResult } from './JobPanel'
import { JobQueue } from './JobQueue'
import { MapView } from './MapView'
import { EventsPanel, SimulationBar, StatusLegend } from './Simulation'
import { SimToggle } from './SimToggle'
import type { ChangePlan } from './Stage2Details'
import { Workspace } from './Workspace'
import './MapWorkspace.css'

interface MapWorkspaceProps {
  view: WorkspaceView
  map: ReturnType<typeof useMapInteraction>
  sim: Simulation
  workspaceScenario: Scenario
  plan: Plan | null
  scenario: Scenario | null
  review: EventReview | null
  job: RunningJob | null
  last: EventRecord | null
  changed: Set<string>
  reviewChanged: Set<string>
  unavailable: Set<string>
  liveRoutes: Record<string, string[]> | null
  required: Set<string>
  roadsFor: (plan: Plan | null) => PlanGeometry | null
  onToggleRequired: (orderId: string) => void
  onReset: () => void
  onChange: ChangePlan
  onAssign: (orderId: string, engineerId: string | null, position: number | 'best') => Promise<AssignResult>
  onGoToOrder: (id: string) => void
  onSwitchMapMode: (mode: MapMode) => void
}

export function MapWorkspace({
  view,
  map,
  sim,
  workspaceScenario,
  plan,
  scenario,
  review,
  job,
  last,
  changed,
  reviewChanged,
  unavailable,
  liveRoutes,
  required,
  roadsFor,
  onToggleRequired,
  onReset,
  onChange,
  onAssign,
  onGoToOrder,
  onSwitchMapMode,
}: MapWorkspaceProps) {
  const { shownRoutes, roadLegs, displayPlan, busy, simMode, workspacePlan, dimmedEngineers, simView, simPicking, simMap, now } = view
  const selectedOrder = map.selectedOrder
  const selectedEngineer = map.selectedEngineer

  function renderRightPanel() {
    if (simMode && workspacePlan) {
      return <EventsPanel sim={sim} view={simView} plan={workspacePlan} scenario={workspaceScenario} reviewing={review !== null} />
    }
    if (plan && scenario && selectedOrder) {
      return (
        <JobPanel
          plan={plan}
          scenario={scenario}
          orderId={selectedOrder}
          change={last?.changes.changed.find((c) => c.orderId === selectedOrder) ?? null}
          busy={busy}
          now={now}
          onChange={onChange}
          onClose={map.clearSelection}
          onGoToOrder={onGoToOrder}
          onSelectEngineer={map.selectEngineer}
          onPreview={map.setCandidate}
          onAssign={onAssign}
        />
      )
    }
    return (
      <JobQueue
        scenario={workspaceScenario}
        plan={liveRoutes ? null : displayPlan}
        filter={map.queueFilter}
        onFilter={map.setQueueFilter}
        selectedOrder={selectedOrder}
        onSelectOrder={map.selectOrder}
        onGoToOrder={onGoToOrder}
        changed={changed}
        required={required}
        onToggleRequired={onToggleRequired}
      />
    )
  }

  const simToggle = (
    <SimToggle on={simMode} disabled={!plan} needsDecision={review !== null} onToggle={() => onSwitchMapMode(simMode ? 'plan' : 'sim')} />
  )

  return (
    <Workspace
      busy={!simMode && job !== null}
      top={simMode && <SimulationBar sim={sim} onReset={onReset} lead={simToggle} />}
      left={
        <div className="left-stack">
          {!simMode && simToggle}
          <EngineerList
            scenario={workspaceScenario}
            plan={workspacePlan}
            now={now}
            onChange={onChange}
            liveRoutes={simMode ? null : liveRoutes}
            selected={selectedEngineer}
            selectedOrder={selectedOrder}
            onSelect={map.selectEngineer}
            onSelectOrder={map.selectOrder}
            unavailable={simMode ? simView.unavailable : unavailable}
            simStates={simMode ? simView.byId : null}
            group={simMode ? simView.group : null}
            onGoToPlace={map.focusPlace}
            filter={map.engineerFilter}
            onFilter={map.setEngineerFilter}
            onHover={map.setHoverEngineer}
          />
        </div>
      }
      map={
        <MapView
          scenario={workspaceScenario}
          plan={workspacePlan}
          routesOverride={simMode ? null : shownRoutes}
          geometry={roadsFor(workspacePlan)}
          placeFocus={map.placeFocus}
          required={required}
          onToggleRequired={onToggleRequired}
          roadLegs={simMode ? null : roadLegs}
          selectedOrder={selectedOrder}
          selectedEngineer={selectedEngineer}
          changed={review ? reviewChanged : changed}
          preview={simMode ? null : map.candidate}
          focus={simMode ? null : map.focus}
          sim={simMap}
          pickPoint={simPicking ? simView.setPicked : null}
          pickedPoint={simPicking ? simView.picked : null}
          onSelectOrder={map.selectOrder}
          onSelectEngineer={map.selectEngineer}
          colorMode={map.colorMode}
          onColorMode={map.setColorMode}
          hoverEngineer={map.hoverEngineer}
          dimmed={dimmedEngineers}
        />
      }
      mapOverlay={
        simMode && (
          <StatusLegend
            states={simView.states}
            active={simView.statusFilter}
            onPick={(status) => simView.setStatusFilter(simView.statusFilter === status ? null : status)}
          />
        )
      }
      right={renderRightPanel()}
    />
  )
}
