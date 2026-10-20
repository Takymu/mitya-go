import { Star } from 'lucide-react'

import { usePluginQuery } from '../data/hooks'
import { useT } from '../i18n/I18nProvider'
import { useSlotContext } from '../slots/Slot'
import './OrderFeedback.css'

export interface CustomerReview {
  stars: number
  comment: string
}

export function SavedOrderFeedback({ feedback }: { feedback: CustomerReview | null }) {
  const t = useT()
  return feedback ? <div className="order-feedback">
    <strong><Star aria-hidden="true" />{t('ui.planning.feedback.score', { stars: feedback.stars })}</strong>
    {feedback.comment.trim() ? <p>{feedback.comment}</p> : null}
  </div> : null
}

export function OrderFeedback({ orderId }: { orderId: string }) {
  const { props, kernel } = useSlotContext()
  const enabled = props.dayId !== null && kernel.enabled('execution-facts')
  const result = usePluginQuery<{ feedback: CustomerReview | null }>('execution-facts.completion', enabled ? { day_id: props.dayId, order_id: orderId } : null)
  return <SavedOrderFeedback feedback={result.data?.feedback ?? null} />
}
