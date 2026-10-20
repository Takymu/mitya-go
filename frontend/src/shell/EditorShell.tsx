import type { ComponentType, CSSProperties, ReactNode } from 'react'

import { cx } from '../classes'
import { CommandPalette } from '../commands/CommandPalette'
import { MapView } from '../components/MapView'
import { Inspector } from '../inspector/Inspector'
import { ListsPanel } from '../lists/ListsPanel'
import { ListsResize } from '../lists/ListsResize'
import { PlanSettingsDialog } from '../settings/PlanSettingsDialog'
import { SettingsDialog } from '../settings/SettingsDialog'
import { ProjectsDialog } from '../tree/ProjectsDialog'
import { LeftPanel } from '../tree/LeftPanel'
import { AnalysisWorkspace } from '../workspaces/AnalysisWorkspace'
import { DayWorkspace } from '../workspaces/DayWorkspace'
import { PlanningWorkspace } from '../workspaces/PlanningWorkspace'
import { useEditor, type Workspace } from './editor-context'
import { ObjectCommands } from './ObjectCommands'
import { Maximizable } from './Maximizable'
import { ProposalBar } from './ProposalBar'
import { SidePanel } from './SidePanel'
import { StatusBar } from './StatusBar'
import { TopBar } from './TopBar'
import './shell.css'

export interface WorkspaceLayout {
  Strip?: ComponentType
  MapOverlay?: ComponentType
  Full?: ComponentType
}

const LAYOUTS: Record<Workspace, WorkspaceLayout> = {
  planning: PlanningWorkspace,
  day: DayWorkspace,
  analysis: AnalysisWorkspace,
}

export function EditorShell({ children }: { children?: ReactNode }) {
  const { workspace, busy, job, view, panels } = useEditor()
  const { Strip, MapOverlay, Full } = LAYOUTS[workspace]
  const running = job !== null && !view.simMode
  const listsOpen = panels.bottom.open
  const style = { '--lists-height': `${panels.bottom.size}px` } as CSSProperties

  return (
    <ObjectCommands>
    <div className={`sh-root sh-${workspace}`}>
      <TopBar />
      <SidePanel side="left">
        <LeftPanel />
      </SidePanel>
      <div className={cx('sh-center', listsOpen && 'lists-open')} style={style} aria-busy={busy}>
        <div className="sh-strip">
          {Strip && <Strip />}
        </div>
        <ProposalBar />
        <Maximizable className={running ? 'sh-map is-running' : 'sh-map'} hidden={Full !== undefined}>
          <ShellMap />
          {MapOverlay && <MapOverlay />}
        </Maximizable>
        {Full && (
          <Maximizable className="sh-full">
            <Full />
          </Maximizable>
        )}
        {listsOpen && <ListsResize />}
        <ListsPanel />
        {children}
      </div>
      <SidePanel side="right">
        <Inspector />
      </SidePanel>
      <StatusBar />
      <SettingsDialog />
      <PlanSettingsDialog />
      <ProjectsDialog />
      <CommandPalette />
    </div>
    </ObjectCommands>
  )
}

function ShellMap() {
  const { view, map, changes, required, actions, review } = useEditor()
  const { simMode, workspaceScenario, workspacePlan, simView, simPicking } = view
  if (!workspaceScenario) {
    return (
      <div className="sh-loading">
        <span className="spinner lg" />
      </div>
    )
  }

  return (
    <MapView
      scenario={workspaceScenario}
      plan={workspacePlan}
      routesOverride={simMode ? null : view.shownRoutes}
      geometry={view.roadsFor(workspacePlan)}
      placeFocus={map.placeFocus}
      required={required}
      onToggleRequired={actions.togglePinned}
      roadLegs={simMode ? null : view.roadLegs}
      selectedOrder={map.selectedOrder}
      selectedEngineer={map.selectedEngineer}
      changed={review ? changes.reviewChanged : changes.changed}
      preview={simMode ? null : map.candidate}
      focus={map.focus}
      sim={view.simMap}
      pickPoint={simPicking ? simView.setPicked : null}
      pickedPoint={simPicking ? simView.picked : null}
      onSelectOrder={map.selectOrder}
      onSelectEngineer={map.selectEngineer}
      onHoverEngineer={map.setHoverEngineer}
      colorMode={map.colorMode}
      onColorMode={map.setColorMode}
      hoverEngineer={map.hoverEngineer}
      dimmed={view.dimmedEngineers}
    />
  )
}
