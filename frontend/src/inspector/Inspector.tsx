import { useState, type ReactNode } from 'react'

import { EngineerList } from '../components/EngineerList'
import { JobPanel } from '../components/JobPanel'
import { JobQueue } from '../components/JobQueue'
import { useT } from '../i18n/I18nProvider'
import { useEditor } from '../shell/editor-context'
import './inspector.css'

export interface InspectorTab {
  id: string
  title: string
  content: ReactNode
}

export function Inspector({ first }: { first?: InspectorTab }) {
  const { view, map, plan, scenario, changes, busy, now, actions } = useEditor()
  const t = useT()
  const [tabId, setTabId] = useState<string | null>(null)
  const orderCard = !view.simMode && plan && scenario && map.selectedOrder
  if (orderCard) {
    return (
      <div className="in-panel">
        <JobPanel
          plan={plan}
          scenario={scenario}
          orderId={map.selectedOrder!}
          change={changes.last?.changes.changed.find((change) => change.orderId === map.selectedOrder) ?? null}
          busy={busy}
          now={now}
          onChange={actions.changeSettings}
          onClose={map.clearSelection}
          onGoToOrder={map.focusOrder}
          onSelectEngineer={map.selectEngineer}
          onPreview={map.setCandidate}
          onAssign={actions.assign}
        />
      </div>
    )
  }

  const tabs: InspectorTab[] = [first ?? { id: 'orders', title: t('ui.shell.inspector.orders'), content: <OrdersTab /> }, { id: 'engineers', title: t('ui.shell.inspector.engineers'), content: <EngineersTab /> }]
  const active = tabs.find((tab) => tab.id === tabId) ?? tabs[0]
  return (
    <div className="in-panel">
      <div className="in-tabs" role="tablist">
        {tabs.map((tab) => (
          <button key={tab.id} type="button" role="tab" aria-selected={tab === active} onClick={() => setTabId(tab.id)}>
            {tab.title}
          </button>
        ))}
      </div>
      <div className="in-body" role="tabpanel">
        {active.content}
      </div>
    </div>
  )
}

function OrdersTab() {
  const { view, map, live, changes, required, actions } = useEditor()
  if (!view.workspaceScenario) {
    return null
  }

  return (
    <JobQueue
      scenario={view.workspaceScenario}
      plan={live.liveRoutes ? null : view.displayPlan}
      filter={map.queueFilter}
      onFilter={map.setQueueFilter}
      selectedOrder={map.selectedOrder}
      onSelectOrder={map.selectOrder}
      onGoToOrder={map.focusOrder}
      changed={changes.changed}
      required={required}
      onToggleRequired={actions.togglePinned}
    />
  )
}

function EngineersTab() {
  const { view, map, live, changes, now, actions } = useEditor()
  if (!view.workspaceScenario) {
    return null
  }

  return (
    <EngineerList
      scenario={view.workspaceScenario}
      plan={view.workspacePlan}
      now={now}
      onChange={actions.changeSettings}
      liveRoutes={view.simMode ? null : live.liveRoutes}
      selected={map.selectedEngineer}
      selectedOrder={map.selectedOrder}
      onSelect={map.selectEngineer}
      onSelectOrder={map.selectOrder}
      unavailable={view.simMode ? view.simView.unavailable : changes.unavailable}
      simStates={view.simMode ? view.simView.byId : null}
      group={view.simMode ? view.simView.group : null}
      onGoToPlace={map.focusPlace}
      filter={map.engineerFilter}
      onFilter={map.setEngineerFilter}
      onHover={map.setHoverEngineer}
    />
  )
}
