import { useT } from '../i18n/I18nProvider'
import type { CandidateRating as Rating } from '../types'
import { ratingScore } from './Stage2Details'

const TIERS = new Set(['excellent', 'good', 'lower'])

export function CandidateRating({ rating }: { rating: Rating | null | undefined }) {
  const t = useT()
  if (!rating) {
    return null
  }
  if (rating.count === 0) {
    return <span className="cand-rating">{t('ui.planning.rating.none')}</span>
  }

  const tier = TIERS.has(rating.tier) ? t(`ui.planning.rating.tier.${rating.tier}`) : rating.tier
  return <span className="cand-rating">{t('ui.planning.rating.line', { score: ratingScore(rating.score), count: rating.count, tier })}</span>
}
