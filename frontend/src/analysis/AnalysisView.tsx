import { useEffect, useMemo, useState } from 'react'

import { useKernelPlan } from '../data/hooks'
import { comparePair } from '../derive'
import { useT } from '../i18n/I18nProvider'
import { useEditor } from '../shell/editor-context'
import type { SimEvent } from '../sim'
import { Slot, SlotContextProvider, useSlotContext } from '../slots/Slot'
import type { Plan } from '../types'
import { BASELINE } from '../useComparedPlans'
import { AnalysisFullscreen } from './AnalysisFullscreen'
import { CompareFlow } from './compare/CompareFlow'
import { sideOf, sourceOf, type Side } from './compare/sides'
import { EngineerChanges } from './EngineerChanges'
import { useAnalysisT } from './i18n'
import { planOptions, PlanPicker, shownPair, type PlanOption } from './PlanPicker'
import { trayLevel, unservedEmergencies } from './tray'
import { verdictText } from './verdict'
import './analysis.css'

export function AnalysisView() {
  const { plan, variants, mine, review, sim, analysisPair, compared, map, kernelDay } = useEditor()
  const slot = useSlotContext()
  const t = useAnalysisT()
  const [scheduleOpen, setScheduleOpen] = useState(false)
  const currentId = plan?.id ?? null
  const proposal: Side | null = review ? { plan: review.record.after, scenario: review.scenario } : null
  const pair = currentId === null ? null : shownPair(analysisPair, currentId, proposal?.plan.id ?? null)
  const loadA = pair && currentId ? sourceOf(pair.a, currentId, proposal) : null
  const loadB = pair && currentId ? sourceOf(pair.b, currentId, proposal) : null
  const slotCandidate = kernelDay && pair && pair.b !== BASELINE && pair.b !== proposal?.plan.id ? pair.b : null
  const otherPlan = useKernelPlan(kernelDay && slotCandidate !== slot.props.planId ? slot.props.dayId : null, slotCandidate)
  const slotPlanId = slotCandidate === slot.props.planId ? slotCandidate : otherPlan.state === 'ready' && otherPlan.data?.plan?.id === slotCandidate ? slotCandidate : null
  const slotVersion = slotPlanId === slot.props.planId ? slot.props.planVersion : otherPlan.data?.plan?.version ?? null
  const slotProps = useMemo(() => ({ ...slot.props, planId: slotPlanId, planVersion: slotVersion }), [slot.props, slotPlanId, slotVersion])
  const analysisPlugins = useMemo(() => kernelDay ? slot.plugins : slot.plugins.filter((plugin) => plugin.id !== 'emergency-stress'), [kernelDay, slot.plugins])

  useEffect(() => {
    for (const id of [loadA, loadB]) {
      if (id !== null && compared.byId[id] === undefined) {
        compared.request(id)
      }
    }
  }, [loadA, loadB, compared.byId, compared.request])

  if (plan === null || currentId === null || pair === null) {
    return null
  }
  const options = planOptions(t, { plan, variants, mine, proposal: proposal?.plan ?? null }, pair)
  const a = sideOf(pair.a, currentId, proposal, compared.byId)
  const b = sideOf(pair.b, currentId, proposal, compared.byId)
  const current = compared.byId[currentId]
  const baselineMissing = (pair.a === BASELINE || pair.b === BASELINE) && current !== undefined && current.baseline === null

  return (
    <div className="an-view">
      <header className="an-head">
        <div className="an-toolbar">
          <PlanPicker pair={pair} options={options} />
          <AnalysisFullscreen />
        </div>
        {a && b && <PlanAlert metrics={b.plan.metrics} events={pair.b === currentId ? sim.events : []} />}
        {a && b && <h2 className="an-verdict">{verdictText(t, comparePair(a.plan.metrics, b.plan.metrics))}</h2>}
        {a && b && <div className="an-view-controls" role="group" aria-label={t('ui.analysis.view.label')}>
          <span>{t('ui.analysis.view.label')}</span>
          <button type="button" aria-pressed={!scheduleOpen} onClick={() => setScheduleOpen(false)}>{t('ui.analysis.view.flow')}</button>
          <button type="button" aria-pressed={scheduleOpen} onClick={() => setScheduleOpen(true)}>{t('ui.analysis.schedule.open')}</button>
        </div>}
      </header>
      {a && b ? (
        <>
          {scheduleOpen ? (
            <EngineerChanges before={a.plan} after={b.plan} scenario={a.scenario} onClose={() => setScheduleOpen(false)} />
          ) : (
            <>
              <CompareFlow
                before={a.plan}
                after={b.plan}
                scenario={a.scenario}
                beforeLabel={titleOf(options, pair.a)}
                afterLabel={titleOf(options, pair.b)}
                selectedOrder={map.selectedOrder}
                onSelectOrder={map.selectOrder}
                onSelectEngineers={map.selectEngineers}
              />
            </>
          )}
          <SlotContextProvider value={slotProps} kernel={slot.kernel} plugins={analysisPlugins}>
            <div className="an-slot an-kpi-cards">
              <Slot name="kpi-card" />
            </div>
            <div className="an-slot">
              <Slot name="analysis" />
            </div>
          </SlotContextProvider>

          <section className="an-chain" />
        </>
      ) : baselineMissing ? (
        <p className="small muted">{t('ui.analysis.baseline.none')}</p>
      ) : (
        <div className="an-loading" role="status" aria-label={t('ui.analysis.loading')}>
          <span className="spinner lg" />
        </div>
      )}
    </div>
  )
}

function titleOf(options: PlanOption[], id: string): string {
  return options.find((option) => option.id === id)?.title ?? id
}

function PlanAlert({ metrics, events }: { metrics: Plan['metrics']; events: SimEvent[] }) {
  const t = useT()
  const level = trayLevel(metrics, events)
  if (level === 'calm') {
    return null
  }
  const unserved = unservedEmergencies(metrics, events)
  const unplaced = metrics.orders_total - metrics.assigned

  const parts: string[] = []
  if (unserved > 0) {
    parts.push(t('ui.analysis.alert.emergencies', { count: unserved }))
  }
  if (unplaced > 0) {
    parts.push(t('ui.analysis.alert.orders', { count: unplaced }))
  }
  if ((metrics.rescheduled ?? 0) > 0) {
    parts.push(t('ui.analysis.tray.rescheduled', { count: metrics.rescheduled ?? 0 }))
  }

  return <p className={`an-alert ${level}`}>{parts.join(' · ')}</p>
}
