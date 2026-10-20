import { useEffect, useRef, useState, type ReactNode } from 'react'

import { cx } from '../classes'
import { useEngineerColor } from '../colors'
import { EngineerList } from '../components/EngineerList'
import { JobPanel } from '../components/JobPanel'
import { JobQueue } from '../components/JobQueue'
import { useT } from '../i18n/I18nProvider'
import type { Translator } from '../i18n/i18n'
import { useEditor } from '../shell/editor-context'
import type { Plan, Scenario } from '../types'
import { EngineerCard } from './EngineerCard'
import { closeTab, homeHolds, inspectedItem, rememberTab, sameItem, tabKey, type InspectorItem } from './inspector-tabs'
import './inspector.css'

export interface InspectorTab {
  id: string
  title: string
  content: ReactNode
}

export function Inspector({ first }: { first?: InspectorTab }) {
  const { view, plan, dayId, selection, selectOrder, selectEngineer } = useEditor()
  const t = useT()
  const strip = useRef<HTMLDivElement>(null)
  const refocus = useRef(false)
  const scenario = view.workspaceScenario
  const ready = Boolean(scenario && view.workspacePlan)
  const selected = ready ? inspectedItem(selection) : null
  const [history, setHistory] = useState<InspectorItem[]>(() => (selected ? [selected] : []))
  const [historyDay, setHistoryDay] = useState(dayId)
  const [homeId, setHomeId] = useState<string | null>(null)
  const [homeOver, setHomeOver] = useState<string | null>(null)
  const leaveHome = () => setHomeOver(null)
  if (historyDay !== dayId) {
    setHistoryDay(dayId)
    setHistory(selected ? [selected] : [])
  }
  const homes: InspectorTab[] = [first ?? { id: 'orders', title: t('ui.planning.inspector.orders'), content: <OrdersTab onPick={leaveHome} /> }, { id: 'engineers', title: t('ui.planning.inspector.engineers'), content: <EngineersTab onPick={leaveHome} /> }]
  const home = homes.find((tab) => tab.id === homeId) ?? homes[0]
  const tabs = scenario ? history.filter((item) => exists(scenario, item)) : []
  if (homeOver !== null && !homeHolds(homeOver, selected)) {
    setHomeOver(null)
  }
  const atHome = selected === null || homeHolds(homeOver, selected)
  const activeKey = atHome ? home.id : tabKey(selected)
  const planLabel = previewLabel(view.workspacePlan, plan, t)

  useEffect(() => {
    if (selected) {
      setHistory((list) => rememberTab(list, selected))
    }
  }, [selected?.kind, selected?.id])

  useEffect(() => {
    const target = refocus.current ? strip.current?.querySelector<HTMLButtonElement>('.in-tab.on .in-open') : null
    if (target) {
      refocus.current = false
      target.focus()
    }
  })

  useEffect(() => {
    strip.current?.querySelector('.in-tab.on')?.scrollIntoView({ block: 'nearest', inline: 'nearest' })
  }, [activeKey, history])

  const open = (item: InspectorItem | null) => {
    leaveHome()
    if (item?.kind === 'engineer') {
      selectEngineer(item.id)
      return
    }
    selectOrder(item?.id ?? null)
  }
  const close = (item: InspectorItem) => {
    const result = closeTab(tabs, item, atHome ? null : selected)
    setHistory(result.tabs)
    refocus.current = true
    if (!sameItem(result.next, selected)) {
      open(result.next)
    }
  }
  const goHome = (id: string) => {
    setHomeId(id)
    setHomeOver(selected ? tabKey(selected) : null)
  }

  return (
    <div className="in-panel">
      <div ref={strip} className="in-tabs" role="tablist" aria-label={t('ui.planning.inspector.tabs')}>
        {homes.map((tab) => (
          <div key={tab.id} className={cx('in-tab home', activeKey === tab.id && 'on')}>
            <button type="button" role="tab" aria-selected={activeKey === tab.id} className="in-open" onClick={() => goHome(tab.id)}>
              <span className="in-label">{tab.title}</span>
            </button>
          </div>
        ))}
        {scenario && tabs.length > 0 && (
          <div className="in-history">
            {tabs.map((item) => (
              <ItemTab key={tabKey(item)} item={item} scenario={scenario} active={activeKey === tabKey(item)} onOpen={open} onClose={close} />
            ))}
          </div>
        )}
      </div>
      <div className="in-body" role="tabpanel" hidden={!atHome}>
        {home.content}
      </div>
      {selected && !atHome && (
        <div className="in-body" role="tabpanel">
          {selected.kind === 'order' ? <OrderCard orderId={selected.id} planLabel={planLabel} /> : <EngineerCard engineerId={selected.id} planLabel={planLabel} />}
        </div>
      )}
    </div>
  )
}

function previewLabel(shown: Plan | null, accepted: Plan | null, t: Translator): string | null {
  if (!shown || !accepted || shown.id === accepted.id) {
    return null
  }
  return shown.event ? t('ui.planning.card.previewEvent', { time: shown.event.time }) : t('ui.planning.card.preview')
}

function exists(scenario: Scenario, item: InspectorItem): boolean {
  const list = item.kind === 'order' ? scenario.orders : scenario.engineers
  return list.some((entry) => entry.id === item.id)
}

interface ItemTabProps {
  item: InspectorItem
  scenario: Scenario
  active: boolean
  onOpen: (item: InspectorItem) => void
  onClose: (item: InspectorItem) => void
}

function ItemTab({ item, scenario, active, onOpen, onClose }: ItemTabProps) {
  const t = useT()
  const colorOf = useEngineerColor()
  const engineer = item.kind === 'engineer' ? scenario.engineers.find((entry) => entry.id === item.id) : undefined
  const urgent = item.kind === 'order' && scenario.orders.find((entry) => entry.id === item.id)?.priority === 'urgent'
  const title = engineer ? engineer.name : t('ui.planning.order.title', { id: item.id })

  return (
    <div className={cx('in-tab', active && 'on')} onAuxClick={(event) => event.button === 1 && onClose(item)}>
      <button
        type="button"
        role="tab"
        aria-selected={active}
        aria-keyshortcuts="Delete"
        className="in-open"
        title={title}
        onClick={() => onOpen(item)}
        onKeyDown={(event) => event.key === 'Delete' && onClose(item)}
      >
        {engineer ? <i className="in-dot" style={{ background: colorOf(engineer.id) }} /> : <i className={cx('in-mark', urgent && 'urgent')} />}
        <span className="in-label">{engineer ? engineer.name : item.id}</span>
      </button>
      <button type="button" className="in-close" tabIndex={-1} aria-hidden title={t('ui.planning.inspector.close', { title })} onClick={() => onClose(item)}>
        ×
      </button>
    </div>
  )
}

function OrderCard({ orderId, planLabel }: { orderId: string; planLabel: string | null }) {
  const { view, plan, map, changes, busy, now, actions } = useEditor()
  if (!view.workspacePlan || !view.workspaceScenario) {
    return null
  }

  return (
    <JobPanel
      plan={view.workspacePlan}
      scenario={view.workspaceScenario}
      orderId={orderId}
      change={changes.last?.changes.changed.find((change) => change.orderId === orderId) ?? null}
      busy={busy || planLabel !== null}
      now={now}
      planLabel={planLabel}
      detailsPlan={plan ?? view.workspacePlan}
      onChange={actions.changeSettings}
      onGoToOrder={map.focusOrder}
      onSelectEngineer={map.selectEngineer}
      onPreview={map.setCandidate}
      onAssign={actions.assign}
    />
  )
}

function OrdersTab({ onPick }: { onPick: () => void }) {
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
      onSelectOrder={(id) => {
        onPick()
        map.selectOrder(id)
      }}
      onGoToOrder={map.focusOrder}
      changed={changes.changed}
      required={required}
      onToggleRequired={actions.togglePinned}
    />
  )
}

function EngineersTab({ onPick }: { onPick: () => void }) {
  const { view, map, live, changes, cursor, now, actions } = useEditor()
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
      onSelect={(id) => {
        onPick()
        map.selectEngineer(id)
      }}
      onSelectOrder={(id) => {
        onPick()
        map.selectOrder(id)
      }}
      unavailable={view.simMode ? view.simView.unavailable : changes.unavailable}
      simStates={view.simMode ? view.simView.byId : cursor?.engineers ?? null}
      group={view.simMode ? view.simView.group : null}
      onGoToPlace={map.focusPlace}
      filter={map.engineerFilter}
      onFilter={map.setEngineerFilter}
      onHover={map.setHoverEngineer}
      expandSelected={false}
    />
  )
}
