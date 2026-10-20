import { useEffect, useMemo, useState } from 'react'

import { Comparison } from '../components/Comparison'
import { KpiStrip } from '../components/KpiStrip'
import { VariantSchedule } from '../components/VariantSchedule'
import { comparePair, kpiFromPlan, type PairComparison } from '../derive'
import { formatKm, formatNumber } from '../i18n/format'
import { useT } from '../i18n/I18nProvider'
import type { Translator } from '../i18n/i18n'
import { useEditor } from '../shell/editor-context'
import type { SimEvent } from '../sim'
import { Slot, SlotContextProvider, useSlotContext } from '../slots/Slot'
import type { Matched, Plan, Scenario } from '../types'
import { BASELINE } from '../useComparedPlans'
import { PairTable } from './PairTable'
import { planOptions, PlanPicker, shownPair, type PlanOption } from './PlanPicker'
import { trayLevel, unservedEmergencies } from './tray'
import './analysis.css'

interface Side {
  plan: Plan
  scenario: Scenario
}

export function AnalysisView() {
  const { plan, variants, mine, review, sim, analysisPair, compared } = useEditor()
  const slot = useSlotContext()
  const t = useT()
  const [scheduleOpen, setScheduleOpen] = useState(true)
  const currentId = plan?.id ?? null
  const proposal: Side | null = review ? { plan: review.record.after, scenario: review.scenario } : null
  const pair = currentId === null ? null : shownPair(analysisPair, currentId, proposal?.plan.id ?? null)
  const loadA = pair && currentId ? sourceOf(pair.a, currentId, proposal) : null
  const loadB = pair && currentId ? sourceOf(pair.b, currentId, proposal) : null
  const slotPlanId = pair && pair.a !== BASELINE && pair.a !== proposal?.plan.id ? pair.a : null
  const slotProps = useMemo(() => ({ ...slot.props, planId: slotPlanId }), [slot.props, slotPlanId])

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
  const againstBaseline = pair.a === currentId && pair.b === BASELINE && current !== undefined

  return (
    <div className="an-view">
      <header className="an-head">
        <PlanPicker pair={pair} options={options} />
        {a && b && <PlanAlert metrics={a.plan.metrics} events={pair.a === currentId ? sim.events : []} />}
        {a && b && <h2 className="an-verdict">{verdictText(t, comparePair(a.plan.metrics, b.plan.metrics))}</h2>}
      </header>
      {a && b ? (
        <>
          <KpiStrip view={kpiFromPlan(a.plan, a.scenario)} live={false} before={b.plan.metrics} baseline={null} />
          <SlotContextProvider value={slotProps} kernel={slot.kernel} plugins={slot.plugins}>
            <div className="an-slot an-kpi-cards">
              <Slot name="kpi-card" />
            </div>
            <div className="an-slot">
              <Slot name="analysis" />
            </div>
          </SlotContextProvider>
          {againstBaseline ? <Comparison matched={current} /> : <PairTable comparison={comparePair(a.plan.metrics, b.plan.metrics)} titleA={titleOf(options, pair.a)} titleB={titleOf(options, pair.b)} />}
          <RatingFacts plan={a.plan} scenario={a.scenario} />
          {scheduleOpen ? (
            <section className="an-schedule">
              <VariantSchedule scenario={a.scenario} before={b.plan} after={a.plan} title={t('ui.analysis.schedule.title')} onClose={() => setScheduleOpen(false)} />
            </section>
          ) : (
            <button type="button" className="an-reopen" onClick={() => setScheduleOpen(true)}>
              {t('ui.analysis.schedule.open')}
            </button>
          )}
          <section className="an-chain" />
        </>
      ) : (
        <div className="an-loading" role="status" aria-label={t('ui.analysis.loading')}>
          <span className="spinner lg" />
        </div>
      )}
    </div>
  )
}

function sourceOf(id: string, currentId: string, proposal: Side | null): string | null {
  if (id === proposal?.plan.id) {
    return null
  }

  return id === BASELINE ? currentId : id
}

function sideOf(id: string, currentId: string, proposal: Side | null, byId: Record<string, Matched>): Side | null {
  if (proposal !== null && id === proposal.plan.id) {
    return proposal
  }
  const matched = byId[id === BASELINE ? currentId : id]
  if (matched === undefined) {
    return null
  }

  return { plan: id === BASELINE ? matched.baseline : matched.optimized, scenario: matched.scenario }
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
  if (metrics.rescheduled > 0) {
    parts.push(t('ui.analysis.tray.rescheduled', { count: metrics.rescheduled }))
  }

  return <p className={`an-alert ${level}`}>{parts.join(' · ')}</p>
}

function RatingFacts({ plan, scenario }: Side) {
  const t = useT()
  const metrics = plan.metrics
  const rated = scenario.engineers.some((engineer) => typeof engineer.rating_average === 'number')
  if (!rated || metrics.rating_average_assigned === undefined) {
    return null
  }
  const tiers = metrics.rating_by_tier ?? {}
  const pool = plan.diagnostics?.available_engineers
  const limit = plan.diagnostics?.technical_limit
  const reserve = metrics.reserve_used ?? 0

  return (
    <dl className="an-facts" aria-label={t('ui.analysis.rating.title')}>
      <Fact label={t('ui.analysis.rating.average')} value={formatNumber(metrics.rating_average_assigned, 2)} />
      <Fact label={t('ui.analysis.rating.tiers')} value={t('ui.analysis.rating.tierValues', { excellent: tiers.excellent ?? 0, good: tiers.good ?? 0, lower: tiers.lower ?? 0 })} />
      {typeof pool === 'number' && <Fact label={t('ui.analysis.rating.reserve')} value={t('ui.analysis.rating.reserveOf', { used: reserve, pool })} />}
      {typeof pool !== 'number' && reserve > 0 && <Fact label={t('ui.analysis.rating.reserve')} value={formatNumber(reserve)} />}
      {typeof limit === 'number' && <Fact label={t('ui.analysis.rating.limit')} value={formatNumber(limit)} />}
    </dl>
  )
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  )
}
