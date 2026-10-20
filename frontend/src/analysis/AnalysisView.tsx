import { useEffect, useMemo, useState } from 'react'

import { VariantSchedule } from '../components/VariantSchedule'
import { useKernelPlan } from '../data/hooks'
import { comparePair, type PairComparison } from '../derive'
import { formatKm } from '../i18n/format'
import { useT } from '../i18n/I18nProvider'
import type { Translator } from '../i18n/i18n'
import { useEditor } from '../shell/editor-context'
import type { SimEvent } from '../sim'
import { Slot, SlotContextProvider, useSlotContext } from '../slots/Slot'
import type { Plan } from '../types'
import { BASELINE } from '../useComparedPlans'
import { CompareFlow } from './compare/CompareFlow'
import { sideOf, sourceOf, type Side } from './compare/sides'
import { planOptions, PlanPicker, shownPair, type PlanOption } from './PlanPicker'
import { trayLevel, unservedEmergencies } from './tray'
import './analysis.css'

export function AnalysisView() {
  const { plan, variants, mine, review, sim, analysisPair, compared, map, kernelDay } = useEditor()
  const slot = useSlotContext()
  const t = useT()
  const [scheduleOpen, setScheduleOpen] = useState(false)
  const currentId = plan?.id ?? null
  const proposal: Side | null = review ? { plan: review.record.after, scenario: review.scenario } : null
  const pair = currentId === null ? null : shownPair(analysisPair, currentId, proposal?.plan.id ?? null)
  const loadA = pair && currentId ? sourceOf(pair.a, currentId, proposal) : null
  const loadB = pair && currentId ? sourceOf(pair.b, currentId, proposal) : null
  const slotCandidate = kernelDay && pair && pair.a !== BASELINE && pair.a !== proposal?.plan.id ? pair.a : null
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
        <PlanPicker pair={pair} options={options} />
        {a && b && <PlanAlert metrics={a.plan.metrics} events={pair.a === currentId ? sim.events : []} />}
        {a && b && <h2 className="an-verdict">{verdictText(t, comparePair(a.plan.metrics, b.plan.metrics))}</h2>}
      </header>
      {a && b ? (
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
          <SlotContextProvider value={slotProps} kernel={slot.kernel} plugins={analysisPlugins}>
            <div className="an-slot an-kpi-cards">
              <Slot name="kpi-card" />
            </div>
            <div className="an-slot">
              <Slot name="analysis" />
            </div>
          </SlotContextProvider>

          {scheduleOpen ? (
            <section className="an-schedule">
              <VariantSchedule
                scenario={a.scenario}
                before={b.plan}
                after={a.plan}
                title={t('ui.analysis.schedule.title')}
                selectedOrder={map.selectedOrder}
                selectedEngineer={map.selectedEngineer}
                onSelectOrder={map.selectOrder}
                onSelectEngineer={map.selectEngineer}
                onClose={() => setScheduleOpen(false)}
              />
            </section>
          ) : (
            <button type="button" className="an-reopen" onClick={() => setScheduleOpen(true)}>
              {t('ui.analysis.schedule.open')}
            </button>
          )}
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

function verdictText(t: Translator, comparison: PairComparison): string {
  const deciding = comparison.rows.find((row) => row.key === comparison.decidedBy)
  if (comparison.winner === null || deciding === undefined) {
    return t('ui.analysis.verdict.equal')
  }
  const winner = comparison.winner === 'a' ? 'A' : 'B'
  const loser = comparison.winner === 'a' ? 'B' : 'A'
  const amount = Math.abs(deciding.delta)

  return t(`ui.analysis.verdict.${deciding.key}`, { winner, loser, count: amount, km: formatKm(amount, 1) })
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
