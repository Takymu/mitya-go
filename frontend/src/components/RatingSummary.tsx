import type { Plan } from '../types'
import { useT } from '../i18n/I18nProvider'
import './RatingSummary.css'

interface RatingSummaryProps {
  plan: Plan
}

export function RatingSummary({ plan }: RatingSummaryProps) {
  const t = useT()
  return (
    <div className="stage2-summary" role="status">
      {t('ui.planning.rating.summary', { score: (plan.metrics.rating_average_assigned ?? 0).toFixed(2), excellent: plan.metrics.rating_by_tier?.excellent ?? 0, good: plan.metrics.rating_by_tier?.good ?? 0, reserve: plan.metrics.reserve_used ?? 0 })}
      {t(plan.diagnostics?.technical_limit_reached ? 'ui.planning.rating.summaryLimit' : 'ui.planning.rating.summaryReserve')}
    </div>
  )
}
