import { useEffect, useMemo, useRef, useState } from 'react'

import { cx } from '../classes'
import { droppedLabel, variantTitle } from '../components/ReviewCard'
import { stopsByOrder, type EventReview } from '../derive'
import { formatDuration, formatKm } from '../i18n/format'
import { useT } from '../i18n/I18nProvider'
import { engineerName, REASON_LABEL } from '../labels'
import { useEditor } from '../shell/editor-context'
import { placedLabel } from '../sim'
import type { Variant } from '../types'
import { planChanges, type PlanChanges } from '../variant-diff'
import type { AlertTarget, DayAlert } from './alerts'
import { useShowsDecision } from './day-mode'
import { moveRadio } from './roving'

const SHOWN_LINES = 4

interface DecisionCardProps {
  review: EventReview
  alert: DayAlert
  onPick: (target: AlertTarget) => void
}

export function DecisionCard({ review, alert, onPick }: DecisionCardProps) {
  const { sim, openReviewDetails } = useEditor()
  const t = useT()
  const { record } = review
  const changes = useMemo(() => planChanges(record.before, record.after), [record])
  const placed = placedLabel(record.event, record.after, review.scenario)
  const card = useRef<HTMLElement>(null)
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
        <button type="button" className="dy-details" onClick={openReviewDetails}>
          {t('ui.day.decision.details')}
        </button>
      </div>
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
      <span className="dy-variant-title">{variantTitle(variant)}</span>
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
