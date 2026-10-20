import { useEffect, useRef, useState } from 'react'

import { compareChange, comparedSides, type ComparedChange, type ComparedSides } from '../analysis/compare/sides'
import { useObjectContextMenu } from '../shell/useObjectContextMenu'
import { cx } from '../classes'
import { useEngineerColor } from '../colors'
import type { VisitChange } from '../derive'
import { useT } from '../i18n/I18nProvider'
import { engineerName } from '../labels'
import type { Translator } from '../i18n/i18n'
import { useEditor } from '../shell/editor-context'
import type { Plan, Scenario } from '../types'
import { EngineerCard } from './EngineerCard'
import { DayOrderCard } from './DayOrderCard'
import { closeTab, inspectedItem, rememberTab, sameItem, tabKey, type InspectorItem } from './inspector-tabs'
import { JobPanel } from '../components/JobPanel'
import { CustomerConfirmation } from './CustomerConfirmation'
import { KernelExplanations } from './KernelExplanations'
import { useKernelPlan } from '../data/hooks'
import { hhmm } from '../time'
import { useParking } from '../map/useParking'
import './inspector.css'

export function Inspector() {
  const { view, plan, dayId, selection, selectOrder, selectEngineer, workspace, analysisPair, compared, review } = useEditor()
  const t = useT()
  const context = useObjectContextMenu()
  const strip = useRef<HTMLDivElement>(null)
  const refocus = useRef(false)
  const scenario = view.workspaceScenario
  const selected = scenario ? inspectedItem(selection) : null
  const [history, setHistory] = useState<InspectorItem[]>(() => (selected ? [selected] : []))
  const [historyDay, setHistoryDay] = useState(dayId)
  if (historyDay !== dayId) {
    setHistoryDay(dayId)
    setHistory(selected ? [selected] : [])
  }
  const tabs = scenario ? history.filter((item) => exists(scenario, item)) : []
  const proposal = review ? { plan: review.record.after, scenario: review.scenario } : null
  const comparison = workspace === 'analysis' && plan ? comparedSides({ current: plan, proposal, analysisPair, byId: compared.byId }) : null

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
  }, [selected?.kind, selected?.id, history])

  const open = (item: InspectorItem | null) => {
    if (item?.kind === 'engineer') {
      selectEngineer(item.id)
      return
    }
    selectOrder(item?.id ?? null)
  }
  const close = (item: InspectorItem) => {
    const result = closeTab(tabs, item, selected)
    setHistory(result.tabs)
    refocus.current = true
    if (!sameItem(result.next, selected)) {
      open(result.next)
    }
  }

  return (
    <div className="in-panel" {...context.handlers}>
      {context.menu}
      <div ref={strip} className="in-tabs" role="tablist" aria-label={t('ui.planning.inspector.tabs')}>
        {tabs.map((item) => (
          <ItemTab key={tabKey(item)} item={item} scenario={scenario!} active={sameItem(item, selected)} onOpen={open} onClose={close} />
        ))}
      </div>
      {selected ? (
        <div className="in-body" role="tabpanel">
          {selected.kind === 'order'
            ? view.workspacePlan
              ? <OrderCard orderId={selected.id} comparison={comparison} />
              : <DayOrderCard orderId={selected.id} />
            : <EngineerCard engineerId={selected.id} planLabel={previewLabel(view.workspacePlan, plan, t)} />}
        </div>
      ) : (
        <div className="in-empty pad muted">{t('ui.inspector.empty')}</div>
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
        data-context-kind={item.kind}
        data-context-id={item.id}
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

function OrderCard({ orderId, comparison }: { orderId: string; comparison: ComparedSides | null }) {
  const { view, plan, map, changes, busy, now, actions, kernel, kernelDayId } = useEditor()
  const t = useT()
  const kernelPlan = useKernelPlan(kernelDayId, view.workspacePlan?.id ?? null)
  const parking = useParking(kernel.enabled('parking') ? kernelDayId : null, view.workspacePlan?.id ?? null).data?.visits.find((visit) => visit.order_id === orderId)
  if (!view.workspacePlan || !view.workspaceScenario) {
    return null
  }
  const compared = comparison ? compareChange(comparison.a.plan, comparison.b.plan, orderId) : null
  const beforeOnly = compared !== null && compared.before !== null && compared.after === null
  const shown = comparison ? (beforeOnly ? comparison.a : comparison.b) : null
  const planLabel = shown ? t(beforeOnly ? 'ui.compare.inspector.before' : 'ui.compare.inspector.after') : previewLabel(view.workspacePlan, plan, t)
  const change = compared?.before && compared?.after ? ({ orderId, before: compared.before, after: compared.after, kinds: compared.kinds, shiftMin: compared.shiftMin ?? 0 } as VisitChange) : null
  const changeText = compared && shown ? comparedText(t, shown.scenario.engineers, compared) : null
  const fields = kernelPlan.data?.orders.find((order) => order.id === orderId)?.fields
  const officialWindow: [string, string] | undefined = typeof fields?.window_start === 'number' && typeof fields.window_end === 'number'
    ? [hhmm(fields.window_start), hhmm(fields.window_end)]
    : undefined

  return (
    <JobPanel
      plan={shown?.plan ?? view.workspacePlan}
      scenario={shown?.scenario ?? view.workspaceScenario}
      orderId={orderId}
      change={comparison ? change : (changes.last?.changes.changed.find((item) => item.orderId === orderId) ?? null)}
      changeText={comparison ? changeText : null}
      busy={busy || planLabel !== null}
      reviewDisabled={kernelDayId !== null && kernelPlan.data?.plan?.status !== 'selected'}
      now={now}
      planLabel={planLabel}
      detailsPlan={shown?.plan ?? plan ?? view.workspacePlan}
      officialWindow={shown === null ? officialWindow : undefined}
      parking={parking && shown === null ? t('ui.inspector.parking', { search: parking.search_minutes, walk: parking.walk_minutes }) : null}
      explanations={kernelDayId !== null ? <KernelExplanations dayId={kernelDayId} planId={(shown?.plan ?? view.workspacePlan).id} orderId={orderId} /> : null}
      confirmation={kernelDayId !== null && kernel.enabled('customer-confirmation') && !planLabel ? (
        <CustomerConfirmation key={`${kernelDayId}:${view.workspacePlan.id}:${orderId}`} dayId={kernelDayId} planId={view.workspacePlan.id} orderId={orderId} busy={busy} at={now} />
      ) : null}
      onChange={actions.changeSettings}
      onGoToOrder={map.focusOrder}
      onSelectEngineer={map.selectEngineer}
      onPreview={map.setCandidate}
      onAssign={actions.assign}
    />
  )
}

function comparedText(t: Translator, engineers: Scenario['engineers'], change: ComparedChange): string | null {
  if (change.before && change.after) {
    return t('ui.compare.inspector.change', {
      before: engineerName(engineers, change.before.engineerId),
      beforeVisit: change.before.position,
      beforeStart: change.before.stop.start,
      after: engineerName(engineers, change.after.engineerId),
      afterVisit: change.after.position,
      afterStart: change.after.stop.start,
    })
  }
  if (change.before) {
    return t('ui.compare.inspector.dropped', {
      engineer: engineerName(engineers, change.before.engineerId),
      visit: change.before.position,
      start: change.before.stop.start,
    })
  }
  if (change.after) {
    return t('ui.compare.inspector.placed', {
      engineer: engineerName(engineers, change.after.engineerId),
      visit: change.after.position,
      start: change.after.stop.start,
    })
  }
  return null
}
