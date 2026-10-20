import { useEffect, useMemo, useState } from 'react'

import { useKernelPlan, usePlanTree } from '../data/hooks'
import { comparePair } from '../derive'
import { useT } from '../i18n/I18nProvider'
import { useEditor } from '../shell/editor-context'
import type { SimEvent } from '../sim'
import { Slot, SlotContextProvider, useSlotContext } from '../slots/Slot'
import type { Plan, SavedPlan } from '../types'
import { fromKernelTree } from '../tree/project-tree'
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
  const { dayId, actions, plan: openedPlan, variants, mine, review, sim, analysisPair, setAnalysisPair, compared, map, kernelDay } = useEditor()
  const tree = usePlanTree()
  const slot = useSlotContext()
  const t = useAnalysisT()
  const [scheduleOpen, setScheduleOpen] = useState(false)
  const [savedState, setSavedState] = useState<{ dayId: string; items: SavedPlan[] }>({ dayId, items: [] })
  const currentId = openedPlan?.id ?? (analysisPair.b === BASELINE ? analysisPair.a : analysisPair.b)
  const plan = openedPlan ?? (currentId === null ? null : compared.byId[currentId]?.optimized ?? null)
  const saved = savedState.dayId === dayId ? savedState.items : []
  const dayPlans = kernelDay && tree.data ? fromKernelTree(tree.data).find((project) => project.id === dayId)?.plans ?? [] : []
  const acceptedId = dayPlans.find((item) => item.status === 'selected' || item.status === 'executing')?.id
  const baseId = dayPlans.find((item) => item.baseline)?.id
  const defaultA = kernelDay ? acceptedId ?? baseId ?? BASELINE : BASELINE
  const defaultB = currentId === defaultA ? dayPlans.find((item) => !item.running && item.id !== defaultA)?.id ?? currentId : currentId
  const kernelTimes = kernelDay ? Object.fromEntries((tree.data?.folders ?? []).flatMap((folder) => folder.days).find((node) => node.day.id === dayId)?.plans.map((row) => [row.plan.id, row.plan.planned_from]) ?? []) : undefined
  const legacyChoiceIds = kernelDay ? '' : [currentId, ...variants.map((item) => item.plan_id), mine?.planId, ...saved.map((item) => `saved:${item.id}`)].filter(Boolean).join(',')
  const knownTimes = Object.fromEntries(Object.entries(compared.byId).map(([id, entry]) => [id, entry.optimized.planned_from]))
  knownTimes[BASELINE] = currentId ? compared.byId[currentId]?.baseline?.planned_from ?? '' : ''
  const proposal: Side | null = review ? { plan: review.record.after, scenario: review.scenario } : null
  const pair = currentId === null ? null : shownPair(analysisPair, currentId, proposal?.plan.id ?? null, defaultA, defaultB ?? currentId)
  const loadA = pair && currentId ? sourceOf(pair.a, currentId, proposal) : null
  const loadB = pair && currentId ? sourceOf(pair.b, currentId, proposal) : null
  const slotCandidate = kernelDay && pair && pair.b !== BASELINE && pair.b !== proposal?.plan.id ? pair.b : null
  const otherPlan = useKernelPlan(kernelDay && slotCandidate !== slot.props.planId ? slot.props.dayId : null, slotCandidate)
  const slotPlanId = slotCandidate === slot.props.planId ? slotCandidate : otherPlan.state === 'ready' && otherPlan.data?.plan?.id === slotCandidate ? slotCandidate : null
  const slotVersion = slotPlanId === slot.props.planId ? slot.props.planVersion : otherPlan.data?.plan?.version ?? null
  const slotProps = useMemo(() => ({ ...slot.props, planId: slotPlanId, planVersion: slotVersion }), [slot.props, slotPlanId, slotVersion])
  const analysisPlugins = useMemo(() => kernelDay ? slot.plugins : slot.plugins.filter((plugin) => plugin.id !== 'emergency-stress'), [kernelDay, slot.plugins])

  useEffect(() => {
    if (kernelDay || !dayId || !actions?.listSaved) {
      return
    }
    let cancelled = false
    actions.listSaved().then((items) => {
      if (!cancelled) setSavedState({ dayId, items })
    }).catch(() => {
      if (!cancelled) setSavedState({ dayId, items: [] })
    })
    return () => { cancelled = true }
  }, [kernelDay, dayId, currentId, actions?.listSaved])

  useEffect(() => {
    if (kernelDay && dayPlans.length > 0 && currentId && proposal === null && (analysisPair.a === null || analysisPair.b === null)) {
      setAnalysisPair({ a: analysisPair.a ?? defaultA, b: analysisPair.b ?? defaultB ?? currentId })
    }
  }, [kernelDay, dayPlans.length, currentId, proposal, analysisPair.a, analysisPair.b, defaultA, defaultB, setAnalysisPair])

  useEffect(() => {
    for (const id of [loadA, loadB]) {
      if (id !== null && compared.byId[id] === undefined) {
        compared.request(id)
      }
    }
  }, [loadA, loadB, compared.byId, compared.request])

  useEffect(() => {
    if (legacyChoiceIds) {
      for (const id of legacyChoiceIds.split(',')) {
        compared.request(id)
      }
    }
  }, [legacyChoiceIds, compared.request])

  if (plan === null || currentId === null || pair === null) {
    return null
  }
  const options = planOptions(t, { plan, variants, mine, saved, proposal: proposal?.plan ?? null, treePlans: kernelDay ? dayPlans : undefined, kernelTimes, knownTimes, baselinePlan: compared.byId[currentId]?.baseline }, pair)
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
