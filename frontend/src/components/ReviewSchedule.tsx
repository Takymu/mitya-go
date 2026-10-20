import { useEffect, useMemo, useState, type ReactNode } from 'react'

import type { EventChanges, EventReview } from '../derive'
import { formatKm } from '../i18n/format'
import { useT } from '../i18n/I18nProvider'
import { tr } from '../i18n/i18n'
import { engineerName } from '../labels'
import type { Plan, Scenario } from '../types'
import { planChanges } from '../variant-diff'
import { Gantt, type Ghost } from './Gantt'
import { reviewTitle, variantTitle } from './ReviewCard'
import './ReviewSchedule.css'

const noop = () => {}

interface ReviewScheduleProps {
  title: string
  badge?: string
  label: string
  before: Plan
  after: Plan
  changes: EventChanges
  scenario: Scenario
  picker?: ReactNode
  selectedOrder?: string | null
  selectedEngineer?: string | null
  onSelectOrder?: (orderId: string) => void
  onSelectEngineer?: (engineerId: string | null) => void
  onClose: () => void
}

export function ReviewSchedule({
  title,
  badge,
  label,
  before,
  after,
  changes,
  scenario,
  picker = null,
  selectedOrder = null,
  selectedEngineer = null,
  onSelectOrder = noop,
  onSelectEngineer = noop,
  onClose,
}: ReviewScheduleProps) {
  const t = useT()
  const [everyone, setEveryone] = useState(false)
  const count = useMemo(() => planChanges(before, after).count, [before, after])
  const name = (id: string) => engineerName(scenario.engineers, id)
  const ghosts = useMemo(() => buildGhosts(changes, name), [changes, scenario])
  const rows = useMemo(() => (everyone ? undefined : changedEngineers(changes)), [everyone, changes])
  const added = useMemo(() => new Set(changes.added.map((ref) => ref.stop.order_id)), [changes])
  const received = useMemo(
    () => new Set(changes.changed.filter((c) => c.kinds.includes('engineer')).map((c) => c.orderId)),
    [changes],
  )
  const titles = useMemo(() => buildTitles(changes, name), [changes, scenario])

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === 'Escape' && onClose()
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onClose])

  return (
    <div className="review-overlay" role="region" aria-label={label}>
      <div className="sched-head">
        <div className="review-title">
          <button type="button" className="ghost small" onClick={onClose}>
            {t('ui.day.details.back')}
          </button>
          <h2>{title}</h2>
          {badge && <span className="review-variant">{badge}</span>}
          {picker}
        </div>
        <div className="review-stats">
          <span className="review-stat">
            <b>{t('ui.day.changes.count', { count })}</b>
          </span>
          <Stat label={t('ui.day.details.orders')} from={before.metrics.assigned} to={after.metrics.assigned} />
          <Stat label={t('ui.day.details.km')} from={formatKm(before.metrics.distance_total_km, 0)} to={formatKm(after.metrics.distance_total_km, 0)} />
          <Stat label={t('ui.day.details.engineers')} from={before.metrics.engineers_used} to={after.metrics.engineers_used} />
        </div>
        <label className="review-toggle">
          <input type="checkbox" checked={everyone} onChange={(e) => setEveryone(e.target.checked)} />
          {t('ui.day.details.everyone')}
        </label>
      </div>
      <div className="review-legend">
        <span className="lg-ghost">{t('ui.day.details.ghost')}</span>
        <span className="lg-added">{t('ui.day.details.added')}</span>
        <span className="lg-received">{t('ui.day.details.received')}</span>
        <span className="lg-removed">{t('ui.day.details.removed')}</span>
      </div>
      <div className="review-gantt">
        <Gantt
          scenario={scenario}
          plan={after}
          now={null}
          nowLabel=""
          selectedOrder={selectedOrder}
          selectedEngineer={selectedEngineer}
          changed={new Set()}
          unavailable={new Set()}
          onSelectOrder={onSelectOrder}
          onSelectEngineer={onSelectEngineer}
          onDropVisit={noop}
          onCarryVisit={noop}
          carried={null}
          dropTarget={null}
          ghosts={ghosts}
          added={added}
          received={received}
          rows={rows}
          readOnly
          describe={(orderId) => titles[orderId]}
        />
      </div>
    </div>
  )
}

interface EventReviewScheduleProps {
  review: EventReview
  onClose: () => void
}

export function EventReviewSchedule({ review, onClose }: EventReviewScheduleProps) {
  const { record, scenario } = review
  const variant = review.variants.find((item) => item.plan_id === record.after.id)
  const badge = variant && variantTitle(variant)
  return (
    <ReviewSchedule
      title={reviewTitle(review, scenario)}
      badge={badge}
      label={tr('ui.day.details.label')}
      before={record.before}
      after={record.after}
      changes={record.changes}
      scenario={scenario}
      onClose={onClose}
    />
  )
}

interface StatProps {
  label: string
  from: number | string
  to: number | string
}

function Stat({ label, from, to }: StatProps) {
  return (
    <span className="review-stat">
      <span className="muted">{label}</span>
      <b>{from === to ? to : tr('ui.day.details.change', { from, to })}</b>
    </span>
  )
}

function changedEngineers(changes: EventChanges): Set<string> {
  return new Set(changes.routes.map((route) => route.engineerId))
}

function buildGhosts(changes: EventChanges, name: (id: string) => string): Ghost[] {
  const moved = changes.changed
    .filter((c) => c.before.engineerId !== c.after.engineerId || c.shiftMin !== 0)
    .map((c) => ({
      engineerId: c.before.engineerId,
      orderId: c.orderId,
      start: c.before.stop.start,
      finish: c.before.stop.finish,
      kind: 'moved' as const,
      title: tr('ui.day.details.ghost-title', { order: c.orderId, time: c.before.stop.start, name: name(c.before.engineerId) }),
    }))
  const removed = changes.removed.map((ref) => ({
    engineerId: ref.engineerId,
    orderId: ref.stop.order_id,
    start: ref.stop.start,
    finish: ref.stop.finish,
    kind: 'removed' as const,
    title: tr('ui.day.details.removed-title', { order: ref.stop.order_id, time: ref.stop.start, name: name(ref.engineerId) }),
  }))
  return [...moved, ...removed]
}

function buildTitles(changes: EventChanges, name: (id: string) => string): Record<string, string> {
  const titles: Record<string, string> = {}
  for (const ref of changes.added) {
    titles[ref.stop.order_id] = tr('ui.day.details.added-title', { order: ref.stop.order_id, from: ref.stop.start, to: ref.stop.finish, name: name(ref.engineerId) })
  }
  for (const c of changes.changed) {
    const who = c.kinds.includes('engineer') ? tr('ui.day.details.change', { from: name(c.before.engineerId), to: name(c.after.engineerId) }) : name(c.after.engineerId)
    titles[c.orderId] = tr('ui.day.details.changed-title', { order: c.orderId, from: c.before.stop.start, to: c.after.stop.start, name: who })
  }
  return titles
}
