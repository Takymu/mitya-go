// @vitest-environment jsdom
import { renderToString } from 'react-dom/server'
import { beforeAll, describe, expect, it } from 'vitest'

import { CandidateRating } from '../src/components/CandidateRating'
import { setServerDictionaries } from '../src/i18n/i18n'
import { candidateFromKernel, type KernelCandidate } from '../src/components/useJobCandidates'

function text(html: string): string {
  return html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ').trim()
}

const kernel: KernelCandidate = {
  engineer_id: 'E02',
  feasible: true,
  reason: null,
  cause: null,
  position: 1,
  arrive: 630,
  start: 640,
  added_m: 1200,
  donor_removed_m: 200,
  total_delta_m: 1000,
  shifted: [{ order_id: 'V-2', from_start: 600, to_start: 610 }],
  preview: { E02: ['V-1', 'V-2'] },
  rating: { tier: 'good', score: 4.4, count: 20 },
}

beforeAll(() => {
  setServerDictionaries({ ru: { reachability: { locked: 'Визит уже начат или выполнен' } } })
})

describe('candidate rating', () => {
  it('shows the tier, the score and the number of reviews', () => {
    expect(text(renderToString(<CandidateRating rating={{ tier: 'good', score: 4.4, count: 20 }} />))).toBe(
      'Оценка 4.40 · 20 отзывов · хороший',
    )
  })

  it('says there are no reviews when the count is zero', () => {
    expect(text(renderToString(<CandidateRating rating={{ tier: 'lower', score: 4, count: 0 }} />))).toBe('нет отзывов')
  })

  it('shows nothing without a rating', () => {
    expect(renderToString(<CandidateRating rating={null} />)).toBe('')
  })

  it('keeps the rating of a kernel candidate and turns its metres and minutes into the list shape', () => {
    const row = candidateFromKernel(kernel)

    expect(row).toMatchObject({
      engineer_id: 'E02',
      arrival: '10:30',
      start: '10:40',
      added_km: 1.2,
      total_delta_km: 1,
      rating: { tier: 'good', score: 4.4, count: 20 },
      shifted: [{ order_id: 'V-2', from_start: '10:00', to_start: '10:10' }],
      preview_routes: { E02: ['V-1', 'V-2'] },
    })
  })

  it('turns a kernel refusal into the reason of the row', () => {
    const row = candidateFromKernel({
      ...kernel,
      feasible: false,
      reason: { key: 'reachability.locked', params: {} },
      arrive: null,
      start: null,
      added_m: null,
      total_delta_m: null,
      shifted: [],
      preview: {},
    })

    expect(row.reason_code).toBe('LOCKED')
    expect(row.arrival).toBeNull()
    expect(row.added_km).toBeNull()
  })
})
