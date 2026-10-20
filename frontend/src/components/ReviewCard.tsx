import { useMemo } from 'react'

import { setDayMode, useDayMode, useDecisionShown } from '../day/day-mode'
import type { EventReview } from '../derive'
import { useT } from '../i18n/I18nProvider'
import { tr } from '../i18n/i18n'
import { SKILL_RU } from '../labels'
import { useEditor } from '../shell/editor-context'
import { describeEvent, eventKindTitle } from '../sim'
import type { Scenario, Variant } from '../types'
import { planChanges } from '../variant-diff'
import './ReviewCard.css'

export function reviewTitle(review: EventReview, scenario: Scenario): string {
  const { event } = review.record
  return tr('ui.day.alert.event', { kind: eventKindTitle(event.type), what: describeEvent(event, scenario) })
}

export function droppedLabel(scenario: Scenario, orderId: string): string {
  const order = scenario.orders.find((o) => o.id === orderId)
  if (!order) {
    return orderId
  }
  return tr('ui.day.decision.dropped', { order: orderId, work: (order.work_type || SKILL_RU[order.skill]).toLowerCase() })
}

export function variantTitle(variant: Variant): string {
  return tr(`ui.day.variant.${variant.key}`)
}

interface ReviewCardProps {
  review: EventReview
  scenario: Scenario
  onDetails: () => void
}

export function ReviewCard({ review, scenario }: ReviewCardProps) {
  const { workspace, setWorkspace, panels, kernel } = useEditor()
  const t = useT()
  const { record } = review
  const count = useMemo(() => planChanges(record.before, record.after).count, [record])
  const mode = useDayMode(kernel)
  const shown = useDecisionShown()
  if (shown) {
    return null
  }
  const reachable = workspace !== 'day' || !panels.right.open || mode === 'execution'

  const open = () => {
    setDayMode('simulation')
    if (workspace !== 'day') {
      setWorkspace('day')
    } else if (!panels.right.open) {
      panels.toggle('right')
    }
  }

  return (
    <div className="review-banner" role="status">
      <b className="review-banner-badge">{t('ui.day.alert.decision')}</b>
      <span className="review-banner-text">{reviewTitle(review, scenario)}</span>
      <span className="review-banner-count">{t('ui.day.changes.count', { count })}</span>
      {reachable && (
        <button type="button" className="primary small" onClick={open}>
          {t('ui.day.decision.open')}
        </button>
      )}
    </div>
  )
}
