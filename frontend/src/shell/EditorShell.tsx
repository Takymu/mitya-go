import { useRef, type ComponentType, type CSSProperties, type ReactNode } from 'react'

import { cx } from '../classes'
import { CommandPalette } from '../commands/CommandPalette'
import { MapView } from '../components/MapView'
import { SplitHandle, useSplitShare } from '../components/SplitHandle'
import { useT } from '../i18n/I18nProvider'
import { PlanSettingsDialog } from '../settings/PlanSettingsDialog'
import { SettingsDialog } from '../settings/SettingsDialog'
import { ProjectsDialog } from '../tree/ProjectsDialog'
import { LeftPanel } from '../tree/LeftPanel'
import { AnalysisWorkspace } from '../workspaces/AnalysisWorkspace'
import { DayWorkspace } from '../workspaces/DayWorkspace'
import { PlanningWorkspace } from '../workspaces/PlanningWorkspace'
import { useEditor, type Workspace } from './editor-context'
import { Maximizable } from './Maximizable'
import { ProposalBar } from './ProposalBar'
import { SidePanel } from './SidePanel'
import { StatusBar } from './StatusBar'
import { TopBar } from './TopBar'
import './shell.css'

export interface WorkspaceLayout {
  Strip?: ComponentType
  MapOverlay?: ComponentType
  Dock?: ComponentType
  Right?: ComponentType
  Full?: ComponentType
}

const LAYOUTS: Record<Workspace, WorkspaceLayout> = {
  planning: PlanningWorkspace,
  day: DayWorkspace,
  analysis: AnalysisWorkspace,
}

export function EditorShell({ children }: { children?: ReactNode }) {
  const { workspace, busy, job, view, plan, review } = useEditor()
  const t = useT()
  const center = useRef<HTMLDivElement>(null)
  const [share, setShare, resetShare] = useSplitShare('layout:dock', 0.62)
  const { Strip, MapOverlay, Dock: WorkspaceDock, Right, Full } = LAYOUTS[workspace]
  const Dock = plan ? WorkspaceDock : undefined
  const style = { '--sh-upper': `${share}fr`, '--sh-lower': `${1 - share}fr` } as CSSProperties
  const running = job !== null && !view.simMode

  return (
    <div className={`sh-root sh-${workspace}`}>
      <TopBar />
      <SidePanel side="left">
        <LeftPanel />
      </SidePanel>
      <div ref={center} className={cx('sh-center', Dock && 'docked', review && 'has-decision')} style={style} aria-busy={busy}>
        <div className="sh-strip">
          <ProposalBar />
          {Strip && <Strip />}
        </div>
        <Maximizable className={running ? 'sh-map is-running' : 'sh-map'} hidden={Full !== undefined}>
          <ShellMap />
          {MapOverlay && <MapOverlay />}
        </Maximizable>
        {Full && (
          <Maximizable className="sh-full">
            <Full />
          </Maximizable>
        )}
        {Dock && <SplitHandle container={center} share={share} onShare={setShare} onReset={resetShare} label={t('ui.shell.dock.resize')} />}
        {Dock && (
          <Maximizable className="sh-dock">
            <Dock />
          </Maximizable>
        )}
        {children}
      </div>
      {Right && (
        <SidePanel side="right">
          <Right />
        </SidePanel>
      )}
      <StatusBar />
      <SettingsDialog />
      <PlanSettingsDialog />
      <ProjectsDialog />
      <CommandPalette />
    </div>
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
      colorMode={map.colorMode}
      onColorMode={map.setColorMode}
      hoverEngineer={map.hoverEngineer}
      dimmed={view.dimmedEngineers}
    />
  )
}
