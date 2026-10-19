import type { Plan } from '../types'
import './RatingSummary.css'

interface RatingSummaryProps {
  plan: Plan
}

export function RatingSummary({ plan }: RatingSummaryProps) {
  return (
    <div className="stage2-summary" role="status">
      ★ {(plan.metrics.rating_average_assigned ?? 0).toFixed(2)} · отличным: {plan.metrics.rating_by_tier?.excellent ?? 0}, хорошим: {plan.metrics.rating_by_tier?.good ?? 0} · резерв задействован: {plan.metrics.reserve_used ?? 0}
      {plan.diagnostics?.technical_limit_reached ? ' · достигнут вычислительный предел резерва; невозможность назначения не доказана' : ' · резерв расширяется по профилям; глобальный оптимум не доказан'}
    </div>
  )
}
