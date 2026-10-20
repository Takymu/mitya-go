import { useContext, useEffect, useMemo, useRef, useState } from 'react'

import { cx } from '../classes'
import { droppedLabel, variantTitle } from '../components/ReviewCard'
import { useCompare, DataContext, useKernelPaths, useKernelPlan } from '../data/hooks'
import { kernelDisplay } from '../data/kernel-display'
import { stopsByOrder, type EventReview } from '../derive'
import { formatDuration, formatKm } from '../i18n/format'
import { useT } from '../i18n/I18nProvider'
import { KernelError } from '../kernel/client'
import type { CompareView, DriftView } from '../kernel/types'
import { engineerName, REASON_LABEL } from '../labels'
import { stripStatus } from '../plan-session'
import { useEditor } from '../shell/editor-context'
import { placedLabel } from '../sim'
import type { Plan, Variant } from '../types'
import { planChanges, type PlanChanges } from '../variant-diff'
import type { AlertTarget, DayAlert } from './alerts'
import { useShowsDecision } from './day-mode'
import { restartDay } from './kernel-commands'
import { moveRadio } from './roving'

const SHOWN_LINES = 4

interface DecisionCardProps {
  review: EventReview
  alert: DayAlert
  onPick: (target: AlertTarget) => void
}

interface DriftCardProps {
  drift: DriftView
  dayId: string | null
  currentPlanId: string | null
  onAccept: () => void
  onDismiss: () => void
}

export function DriftCard({ drift, dayId, currentPlanId, onAccept, onDismiss }: DriftCardProps) {
  const t = useT()
  const card = useRef<HTMLElement>(null)
  const planView = useKernelPlan(dayId, drift.plan.id)
  const paths = useKernelPaths(dayId, drift.plan.id)
  const compared = useCompare(currentPlanId, drift.plan.id)
  const display = useMemo(() => (planView.data === null ? null : kernelDisplay(planView.data, paths.data)), [planView.data, paths.data])
  useShowsDecision()
  useEffect(() => {
    card.current?.focus()
  }, [])

  return (
    <section ref={card} className="dy-decision" aria-label={t('ui.day.drift.title')} tabIndex={-1}>
      <header className="dy-decision-head" role="alert">
        <span className="dy-decision-badge">{t('ui.day.drift.title')}</span>
      </header>
      <p className="dy-decision-added">{t(drift.reason)}</p>
      {display && <DriftFigures plan={display.plan} compared={compared.data} />}
      {compared.data && <DriftChanges compare={compared.data} />}
      <div className="dy-decision-actions">
        <button type="button" className="primary" onClick={onAccept}>
          {t('ui.day.drift.accept')}
        </button>
        <button type="button" className="ghost" onClick={onDismiss}>
          {t('ui.day.decision.keep')}
        </button>
      </div>
    </section>
  )
}

function DriftFigures({ plan, compared }: { plan: Plan; compared: CompareView | null }) {
  const t = useT()
  const { metrics } = plan
  const changes = compared === null ? '' : t('ui.day.changes.count', { count: compared.changes })

  return (
    <p className="dy-decision-added">
      {t('ui.day.decision.figures', {
        changes,
        assigned: metrics.assigned,
        total: metrics.orders_total,
        engineers: metrics.engineers_used,
        km: formatKm(metrics.distance_total_km, 0),
      })}
    </p>
  )
}

function DriftChanges({ compare }: { compare: CompareView }) {
  const t = useT()
  const dropped = compare.visits.filter((visit) => visit.kind === 'dropped')
  const moved = compare.visits.filter((visit) => visit.kind === 'moved').length

  return (
    <ul className="dy-changes-lines">
      {moved > 0 && <li>{t('ui.compare.changes.reassigned', { count: moved, total: compare.orders })}</li>}
      {dropped.length > 0 && (
        <li className="dy-removed">{t('ui.day.drift.dropped', { orders: dropped.map((visit) => visit.order_id).join(', ') })}</li>
      )}
    </ul>
  )
}

export function DecisionCard({ review, alert, onPick }: DecisionCardProps) {
  const { sim, openReviewDetails, openRecovery, kernelDayId, setDay, setWorkspace } = useEditor()
  const store = useContext(DataContext)
  const t = useT()
  const { record } = review
  const changes = useMemo(() => planChanges(record.before, record.after), [record])
  const placed = placedLabel(record.event, record.after, review.scenario)
  const card = useRef<HTMLElement>(null)
  const [askRestart, setAskRestart] = useState(false)
  const [restarting, setRestarting] = useState(false)
  const [restartError, setRestartError] = useState<string | null>(null)
  useShowsDecision()
  useEffect(() => {
    card.current?.focus()
  }, [])

  const apply = () => {
    if (record.after.id === review.chosen) {
      sim.annotate(record.event, changes, placed)
    }
    review.decide(true)
  }

  const restart = async () => {
    if (kernelDayId === null) {
      return
    }
    setRestarting(true)
    setRestartError(null)
    try {
      const committed = await restartDay(store.transport, kernelDayId)
      setRestarting(false)
      setAskRestart(false)
      if (committed.day_id !== null) {
        setDay(committed.day_id)
        setWorkspace('day')
      }
      sim.reset([], sim.range[0], [])
      store.invalidate()
      review.decide(false)
    } catch (error) {
      const reason = error instanceof KernelError ? error.reasons[0] : null
      setRestarting(false)
      setRestartError(t('ui.day.restart.failed', { reason: reason === null || reason === undefined ? stripStatus((error as Error).message) : t(reason) }))
    }
  }

  return (
    <section ref={card} className="dy-decision" aria-label={alert.title} tabIndex={-1}>
      <header className="dy-decision-head" role="alert">
        <span className="dy-decision-badge">{alert.title}</span>
        {alert.time && <span className="dy-time">{alert.time}</span>}
      </header>
      <button type="button" className="dy-decision-event" disabled={!alert.target} onClick={() => alert.target && onPick(alert.target)}>
        {alert.text}
      </button>
      {review.variants.length > 1 && <VariantList review={review} />}
      {placed && <p className="dy-decision-added">{placed}</p>}
      <ChangeSummary changes={changes} review={review} />
      <LateWarnings review={review} />
      <div className="dy-decision-actions">
        <ApplyButton review={review} onApply={apply} />
        <button type="button" className="ghost" onClick={() => review.decide(false)}>
          {t('ui.day.decision.keep')}
        </button>
        {kernelDayId !== null && (
          <button type="button" className="ghost" onClick={() => { setRestartError(null); setAskRestart(true) }}>
            {t('ui.day.restart')}
          </button>
        )}
        <button type="button" className="dy-details" onClick={openReviewDetails}>
          {t('ui.day.decision.details')}
        </button>
        {openRecovery && (
          <button type="button" className="dy-recovery" onClick={openRecovery}>
            {t('ui.recovery.title')}
          </button>
        )}
      </div>
      {askRestart && (
        <div className="dy-ask" role="alertdialog" aria-label={t('ui.day.restart.ask')}>
          <p>{t('ui.day.restart.ask')}</p>
          <button type="button" className="danger" autoFocus disabled={restarting} onClick={() => void restart()}>
            {t('ui.day.restart.start')}
          </button>
          <button type="button" className="ghost" onClick={() => setAskRestart(false)}>
            {t('ui.common.cancel')}
          </button>
        </div>
      )}
      {restartError !== null && (
        <p className="dy-alert-text" role="alert">
          {restartError}
        </p>
      )}
    </section>
  )
}

function ChangeSummary({ changes, review }: { changes: PlanChanges; review: EventReview }) {
  const t = useT()
  const { scenario } = review
  const name = (id: string) => engineerName(scenario.engineers, id)

  return (
    <div className="dy-changes">
      <p className="dy-changes-count">{t('ui.day.changes.count', { count: changes.count })}</p>
      <ul className="dy-changes-lines">
        {changes.transferred.slice(0, SHOWN_LINES).map((transfer) => (
          <li key={transfer.orderId}>{t('ui.day.changes.transfer', { order: transfer.orderId, to: name(transfer.to) })}</li>
        ))}
        <MoreLines total={changes.transferred.length} />
        {changes.shifted.length > 0 && <li>{t('ui.day.changes.shifted', { count: changes.shifted.length })}</li>}
        {changes.removed.slice(0, SHOWN_LINES).map((orderId) => (
          <li key={orderId} className="dy-removed">
            {t('ui.day.changes.removed', { order: droppedLabel(scenario, orderId), reason: removalReason(review, orderId) })}
          </li>
        ))}
        <MoreLines total={changes.removed.length} />
        {changes.order.length > 0 && <li className="dy-muted">{t('ui.day.changes.order', { count: changes.order.length })}</li>}
      </ul>
    </div>
  )
}

function MoreLines({ total }: { total: number }) {
  const t = useT()
  const hidden = total - SHOWN_LINES
  if (hidden <= 0) {
    return null
  }
  return <li className="dy-muted">{t('ui.day.changes.more', { count: hidden })}</li>
}

function removalReason(review: EventReview, orderId: string): string {
  const { event, after } = review.record
  const detail = after.unassigned.find((item) => item.order_id === orderId)?.detail
  if (detail) {
    return detail
  }
  const cancelled = event.type === 'cancel_order' && event.order_id === orderId
  return REASON_LABEL[cancelled ? 'CANCELLED' : 'CAPACITY'].toLowerCase()
}

interface VariantLoss {
  emergencies: number
  orders: string[]
}

function variantLoss(variant: Variant, review: EventReview): VariantLoss {
  const best = review.variants.find((item) => item.plan_id === review.recommended)
  const kept = new Set(review.dropsByPlan[review.recommended] ?? [])
  const orders = (review.dropsByPlan[variant.plan_id] ?? []).filter((id) => !kept.has(id))
  const emergencies = best ? Math.max(0, best.metrics.urgent_assigned - variant.metrics.urgent_assigned) : 0
  return { emergencies, orders }
}

type Reason = { key: string; params: Record<string, string | number> }

function recommendReason(review: EventReview): Reason | null {
  const best = review.variants.find((item) => item.plan_id === review.recommended)
  const others = review.variants.filter((item) => item.plan_id !== review.recommended)
  if (!best || others.length === 0) return null
  const ladder = [
    (variant: Variant) => variant.metrics.urgent_assigned,
    (variant: Variant) => variant.metrics.assigned,
    (variant: Variant) => -variant.metrics.engineers_used,
    (variant: Variant) => -variant.metrics.distance_total_km,
    (variant: Variant) => -(review.changesByPlan[variant.plan_id]?.count ?? 0),
  ]
  const keys = ['emergencies', 'orders', 'engineers', 'km', 'changes']
  const rank = (variant: Variant) => ladder.map((value) => value(variant))
  const runner = others.reduce((top, item) => (compareRanks(rank(item), rank(top)) > 0 ? item : top))
  const index = ladder.findIndex((value) => value(best) !== value(runner))
  if (index < 0 || ladder[index](best) < ladder[index](runner)) return null
  const gap = Math.abs(ladder[index](best) - ladder[index](runner))
  return { key: `ui.day.decision.why.${keys[index]}`, params: { count: keys[index] === 'km' ? formatKm(gap, 0) : gap } }
}

function compareRanks(left: number[], right: number[]): number {
  const index = left.findIndex((value, at) => value !== right[at])
  return index < 0 ? 0 : left[index] - right[index]
}

function VariantList({ review }: { review: EventReview }) {
  const t = useT()
  const ids = review.variants.map((variant) => variant.plan_id)

  return (
    <div className="dy-variants" role="radiogroup" aria-label={t('ui.day.decision.variants')} onMouseLeave={() => review.onPreview(null)}>
      {review.variants.map((variant) => (
        <VariantRow key={variant.plan_id} variant={variant} review={review} ids={ids} />
      ))}
    </div>
  )
}

function VariantRow({ variant, review, ids }: { variant: Variant; review: EventReview; ids: string[] }) {
  const t = useT()
  const drops = review.dropsByPlan[variant.plan_id] ?? []
  const changes = review.changesByPlan[variant.plan_id]
  const { metrics } = variant
  const chosen = review.chosen === variant.plan_id
  const recommended = review.recommended === variant.plan_id
  const loss = recommended ? null : variantLoss(variant, review)
  const reason = recommended ? recommendReason(review) : null

  return (
    <button
      type="button"
      role="radio"
      aria-checked={chosen}
      tabIndex={chosen ? 0 : -1}
      className={cx('dy-variant', chosen && 'on', review.previewed === variant.plan_id && 'hover')}
      onMouseEnter={() => review.onPreview(variant.plan_id)}
      onFocus={() => review.onPreview(variant.plan_id)}
      onBlur={() => review.onPreview(null)}
      onClick={() => review.onChoose(variant.plan_id)}
      onKeyDown={(event) => moveRadio(event, ids, review.chosen, review.onChoose)}
    >
      <i className="dy-radio" aria-hidden />
      <span className="dy-variant-title">
        {variant.name === 'kernel' ? variant.title : variantTitle(variant)}
        {recommended && <span className="dy-variant-mark">{t('ui.day.decision.recommended')}</span>}
      </span>
      {recommended && reason && <span className="dy-variant-why">{t(reason.key, reason.params)}</span>}
      <span className="dy-variant-figures">
        {t('ui.day.decision.figures', {
          changes: changes ? t('ui.day.changes.count', { count: changes.count }) : '',
          assigned: metrics.assigned,
          total: metrics.orders_total,
          engineers: metrics.engineers_used,
          km: formatKm(metrics.distance_total_km, 0),
        })}
      </span>
      {drops.length > 0 && <span className="dy-variant-drops">{t('ui.day.decision.drops', { count: drops.length })}</span>}
      {loss !== null && loss.emergencies > 0 && (
        <span className="dy-variant-loss">{t('ui.day.decision.loss-emergency', { count: loss.emergencies })}</span>
      )}
      {loss !== null && loss.orders.length > 0 && (
        <span className="dy-variant-loss">
          {t('ui.day.decision.loss-orders', { orders: loss.orders.map((id) => droppedLabel(review.scenario, id)).join(', ') })}
        </span>
      )}
    </button>
  )
}

function LateWarnings({ review }: { review: EventReview }) {
  const t = useT()
  const { record, scenario } = review
  const stopsBefore = stopsByOrder(record.before)
  const late = record.changes.lateWindowStops.filter((ref) => !(stopsBefore[ref.stop.order_id]?.stop.late_min > 0))
  if (late.length === 0) {
    return null
  }

  return (
    <section className="dy-late">
      <h3>{t('ui.day.decision.warn')}</h3>
      <ul>
        {late.slice(0, SHOWN_LINES).map((ref) => (
          <li key={ref.stop.order_id}>
            {t('ui.day.decision.late', {
              order: ref.stop.order_id,
              name: engineerName(scenario.engineers, ref.engineerId),
              time: ref.stop.start,
              late: formatDuration(ref.stop.late_min),
            })}
          </li>
        ))}
        <MoreLines total={late.length} />
      </ul>
    </section>
  )
}

function ApplyButton({ review, onApply }: { review: EventReview; onApply: () => void }) {
  const t = useT()
  const dropped = review.dropsByPlan[review.chosen] ?? []
  const [asking, setAsking] = useState(false)
  const asked = useRef(false)
  useEffect(() => setAsking(false), [review.chosen])

  const press = () => {
    if (dropped.length === 0) {
      onApply()
      return
    }
    asked.current = true
    setAsking(true)
  }

  if (!asking) {
    return (
      <button type="button" className="primary" autoFocus={asked.current} onClick={press}>
        {t('ui.common.apply')}
      </button>
    )
  }
  return (
    <div className="dy-ask" role="alertdialog" aria-label={t('ui.day.decision.drop-title')}>
      <p>{t('ui.day.decision.drop-ask', { orders: dropped.map((id) => droppedLabel(review.scenario, id)).join(', ') })}</p>
      <button type="button" className="danger" autoFocus onClick={onApply}>
        {t('ui.day.decision.drop-apply')}
      </button>
      <button type="button" className="ghost" onClick={() => setAsking(false)}>
        {t('ui.common.cancel')}
      </button>
    </div>
  )
}
