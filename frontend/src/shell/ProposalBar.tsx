import { useState } from 'react'

import { reviewTitle } from '../components/ReviewCard'
import { useDecisionShown, setDayMode } from '../day/day-mode'
import { useT } from '../i18n/I18nProvider'
import { describeEvent, eventKindTitle } from '../sim'
import type { EventKind } from '../types'
import { planChanges } from '../variant-diff'
import { useEditor } from './editor-context'

export function ProposalBar() {
  const { review, workspace, setWorkspace, openReviewDetails } = useEditor()
  const t = useT()
  const shown = useDecisionShown()
  const [tooltipDismissed, setTooltipDismissed] = useState(false)
  const event = review?.record.event
  const count = review ? t('ui.day.changes.count', { count: planChanges(review.record.before, review.record.after).count }) : ''
  const fullText = review && !shown ? `${t('ui.day.alert.decision')}. ${reviewTitle(review, review.scenario)}. ${count}` : ''

  const openDecision = () => {
    setDayMode('simulation')
    if (workspace !== 'day') {
      setWorkspace('day')
      window.setTimeout(() => document.getElementById('ls-tab-events')?.click(), 0)
      return
    }
    document.getElementById('ls-tab-events')?.click()
  }

  return (
    <>
      <span className="sh-proposal-live" role="status" aria-live="polite">{fullText}</span>
      {review && event && !shown && (
        <div
          className={`sh-proposal sh-proposal-${event.type}`}
          onMouseLeave={() => setTooltipDismissed(false)}
          onBlur={(e) => { if (!e.currentTarget.contains(e.relatedTarget)) setTooltipDismissed(false) }}
          onKeyDown={(e) => { if (e.key === 'Escape') setTooltipDismissed(true) }}
        >
          <EventGlyph kind={event.type} />
          <button type="button" className="sh-proposal-open" aria-label={`${t('ui.day.decision.open')}: ${fullText}`} onClick={openDecision}>
            <span className="sh-proposal-title">{t('ui.day.alert.decision')} · {eventKindTitle(event.type)}</span>
            <span className="sh-proposal-summary">{describeEvent(event, review.scenario)} · {count}</span>
          </button>
          <button type="button" className="sh-proposal-details" aria-label={t('ui.day.decision.details')} onClick={openReviewDetails}>
            <svg className="glyph" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
              <circle cx="8" cy="8" r="6" />
              <path d="M8 7v4M8 5h.01" />
            </svg>
          </button>
          <span className="sh-proposal-tooltip" hidden={tooltipDismissed} aria-hidden="true">{fullText}</span>
        </div>
      )}
    </>
  )
}

function EventGlyph({ kind }: { kind: EventKind }) {
  return (
    <svg className="glyph sh-proposal-kind" viewBox="0 0 18 18" fill="none" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      {kind === 'urgent_order' && <path d="M9 2c1 3-2 4-1 7-2-1-2-3-2-4-3 3-3 5-3 7a6 6 0 0 0 12 0c0-3-2-6-4-7 0 2-1 3-2 4 0-2 1-4 0-7Z" />}
      {kind === 'new_order' && <><circle cx="9" cy="9" r="6" /><path d="M9 6v6M6 9h6" /></>}
      {kind === 'cancel_order' && <><circle cx="9" cy="9" r="6" /><path d="m6.5 6.5 5 5m0-5-5 5" /></>}
      {kind === 'engineer_delayed' && <><circle cx="9" cy="9" r="6" /><path d="M9 5.5V9l2.5 1.5" /></>}
      {kind === 'engineer_unavailable' && <><circle cx="7" cy="6" r="2" /><path d="M2.5 14c.5-2 2-3 4.5-3m4-1 4 4m0-4-4 4" /></>}
    </svg>
  )
}
