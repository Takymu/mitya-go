import { Star, X } from 'lucide-react'
import { useEffect, useRef, useState } from 'react'

import { useT } from '../../i18n/I18nProvider'

export interface DayReview {
  order_id: string
  stars: number
  comment: string
  at: string
}

const STARS = [1, 2, 3, 4, 5]

export function ReviewScore({ review }: { review: DayReview }) {
  const t = useT()
  return <div className="ea-review">
    <span className="ea-review-score">
      <span className="ea-review-stars" aria-hidden="true">{STARS.map((star) => <Star key={star} className={star <= review.stars ? 'filled' : undefined} />)}</span>
      {t('ui.engineer-app.review.score', { stars: review.stars })}
    </span>
    {review.comment.trim() ? <p>{review.comment}</p> : null}
  </div>
}

export function ReviewNotices({ reviews }: { reviews: DayReview[] | null }) {
  const t = useT()
  const previous = useRef<DayReview[] | null>(null)
  const [pending, setPending] = useState<DayReview[]>([])
  useEffect(() => {
    if (reviews === null) {
      return
    }
    const fresh = previous.current === null ? [] : reviews.filter((review) => !previous.current!.some((old) => sameReview(old, review)))
    previous.current = reviews
    setPending((items) => [...items.filter((item) => reviews.some((review) => sameReview(item, review)) && !fresh.some((review) => sameReview(item, review))), ...fresh])
  }, [reviews])

  return <>{pending.map((review) => <div className="ea-review-notice" key={review.order_id}>
    <span role="status">{t('ui.engineer-app.review.received', { stars: review.stars, order: review.order_id })}</span>
    <button type="button" className="ea-quiet" aria-label={t('ui.engineer-app.review.close')} onClick={() => setPending((items) => items.filter((item) => item.order_id !== review.order_id))}><X aria-hidden="true" /></button>
  </div>)}</>
}

function sameReview(a: DayReview, b: DayReview) {
  return a.order_id === b.order_id && a.at === b.at && a.stars === b.stars && a.comment === b.comment
}
