import { ChevronDown, ChevronRight, MapPin } from 'lucide-react'
import { useState, type ReactNode } from 'react'

import { runCommand } from '../commands/registry'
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
  past?: PastOrder | null
}

export interface PastOrder {
  id: string
  work_type: string
  task: string
  address: string
  lat: number
  lon: number
  date: string
  planned_min: number
  actual_min: number
  arrive: string
  finish: string
  result: string
}

const localDate = (value: string) => new Date(`${value}T12:00:00`)

export function PastOrderCard({ order }: { order: PastOrder }) {
  const t = useT()
  const lang = useLang()
  const rows: [string, ReactNode][] = [
    ['address', <span tabIndex={0} data-context-kind="address" data-context-id={order.id} data-context-address={order.address} data-context-lat={order.lat} data-context-lon={order.lon}>{order.address}</span>],
    ['date', new Intl.DateTimeFormat(lang, { dateStyle: 'long' }).format(localDate(order.date))],
    ['work', order.task ? `${order.work_type}, ${order.task}` : order.work_type],
    ['onSite', t('ui.planning.reviews.past.onSiteValue', { actual: order.actual_min, planned: order.planned_min })],
    ['arrive', order.arrive],
    ['finish', order.finish],
    ['result', order.result],
  ]
  return (
    <section className="past-order" aria-label={t('ui.planning.reviews.past.title', { id: order.id })}>
      <dl>
        {rows.map(([key, value]) => (
          <div key={key}>
            <dt>{t(`ui.planning.reviews.past.${key}`)}</dt>
            <dd className={key === 'onSite' && order.actual_min > order.planned_min ? 'is-over' : undefined}>{value}</dd>
          </div>
        ))}
      </dl>
      <button type="button" className="ghost small" onClick={() => runCommand('object.address.map', { address: order.address, point: [order.lat, order.lon] })}>
        <MapPin className="past-order-icon" aria-hidden="true" />
        {t('ui.planning.reviews.past.map')}
      </button>
    </section>
  )
}

function PastOrderHeading({ order, open, onToggle }: { order: PastOrder; open: boolean; onToggle: () => void }) {
  const t = useT()
  const lang = useLang()
  const Chevron = open ? ChevronDown : ChevronRight
  const date = new Intl.DateTimeFormat(lang, { day: 'numeric', month: 'short' }).format(localDate(order.date))
  return (
    <button type="button" className="engineer-review-order" aria-expanded={open} onClick={onToggle}>
      <Chevron className="past-order-icon" aria-hidden="true" />
      <span>{t('ui.planning.reviews.past.heading', { type: order.work_type, id: order.id, date })}</span>
    </button>
  )
}

export function EngineerReviews({ reviews, error, children }: { reviews: Review[] | null; error: string; children: ReactNode }) {
  const t = useT()
  const lang = useLang()
  const dateFormat = new Intl.DateTimeFormat(lang, { dateStyle: 'medium', timeStyle: 'short' })
  const [opened, setOpened] = useState<number | null>(null)

  return (
    <details className="engineer-reviews">
      <summary title={t('ui.planning.reviews.open')}>{children}</summary>
      <section aria-label={t('ui.planning.reviews.title')}>
        {reviews === null ? <p role="status">{error || t('ui.planning.reviews.loading')}</p> : reviews.length === 0 ? <p>{t('ui.planning.rating.none')}</p> : (
          <ol className="engineer-reviews-list">
            {reviews.map((review, index) => {
              const timestamp = (review.at ?? review.updated_at)?.trim()
              const at = timestamp ? new Date(timestamp.replace(/(?:Z|[+-]\d{2}:\d{2})$/, '')) : null
              const orderId = review.order_id?.trim()
              const author = review.author?.trim()
              const label = review.stars >= 5 ? 'excellent' : review.stars >= 4 ? 'good' : 'remarks'
              return (
                <li key={review.completion_id ?? index}>
                  {review.past ? <PastOrderHeading order={review.past} open={opened === index} onToggle={() => setOpened(opened === index ? null : index)} /> : null}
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
                  {review.past && opened === index ? <PastOrderCard order={review.past} /> : null}
                </li>
              )
            })}
          </ol>
        )}
      </section>
    </details>
  )
}
