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
  comment?: string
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
              const timestamp = (review.at ?? review.updated_at)?.trim()
              const at = timestamp ? new Date(timestamp) : null
              const orderId = review.order_id?.trim()
              const author = review.author?.trim()
              const label = review.stars >= 5 ? 'excellent' : review.stars >= 4 ? 'good' : 'remarks'
              return (
                <li key={review.completion_id ?? index}>
                  <strong>{t('ui.planning.reviews.score', { stars: review.stars })}</strong>
                  {orderId || at || author ? (
                    <dl>
                      {orderId ? (
                        <div>
                          <dt>{t('ui.planning.reviews.order')}</dt>
                          <dd>{orderId}</dd>
                        </div>
                      ) : null}
                      {at ? (
                        <div>
                          <dt>{t('ui.planning.reviews.date')}</dt>
                          <dd><time dateTime={timestamp}>{Number.isNaN(at.getTime()) ? timestamp : dateFormat.format(at)}</time></dd>
                        </div>
                      ) : null}
                      {author ? (
                        <div>
                          <dt>{t('ui.planning.reviews.author')}</dt>
                          <dd>{author}</dd>
                        </div>
                      ) : null}
                    </dl>
                  ) : null}
                  {review.comment?.trim()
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
