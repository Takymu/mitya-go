import type { ReactNode } from 'react'

import { useLang, useT } from '../i18n/I18nProvider'
import './EngineerReviews.css'

export interface Review {
  completion_id?: string
  order_id?: string | null
  at?: string | null
  updated_at?: string
  author?: string | null
  stars: number
  comment: string
}

export function EngineerReviews({ reviews, error, children }: { reviews: Review[] | null; error: string; children: ReactNode }) {
  const t = useT()
  const lang = useLang()
  const dateFormat = new Intl.DateTimeFormat(lang, { dateStyle: 'medium' })

  return (
    <details className="engineer-reviews">
      <summary title={t('ui.planning.reviews.open')}>{children}</summary>
      <section aria-label={t('ui.planning.reviews.title')}>
        {reviews === null ? <p role="status">{error || t('ui.planning.reviews.loading')}</p> : reviews.length === 0 ? <p>{t('ui.planning.rating.none')}</p> : (
          <ol className="engineer-reviews-list">
            {reviews.map((review, index) => {
              const timestamp = review.at ?? review.updated_at
              const at = timestamp ? new Date(timestamp) : null
              const label = review.stars >= 5 ? 'excellent' : review.stars >= 4 ? 'good' : 'remarks'
              return (
                <li key={review.completion_id ?? index}>
                  <strong>{t('ui.planning.reviews.score', { stars: review.stars })}</strong>
                  <dl>
                    <div>
                      <dt>{t('ui.planning.reviews.order')}</dt>
                      <dd>{review.order_id || t('ui.planning.reviews.orderMissing')}</dd>
                    </div>
                    <div>
                      <dt>{t('ui.planning.reviews.date')}</dt>
                      <dd>{at ? <time dateTime={timestamp}>{Number.isNaN(at.getTime()) ? timestamp : dateFormat.format(at)}</time> : t('ui.planning.reviews.dateMissing')}</dd>
                    </div>
                    <div>
                      <dt>{t('ui.planning.reviews.author')}</dt>
                      <dd>{review.author || t('ui.planning.reviews.authorMissing')}</dd>
                    </div>
                  </dl>
                  {review.comment.trim()
                    ? <blockquote>{review.comment}</blockquote>
                    : <p className="engineer-review-label">{t(`ui.planning.reviews.label.${label}`)}</p>}
                </li>
              )
            })}
          </ol>
        )}
      </section>
    </details>
  )
}
