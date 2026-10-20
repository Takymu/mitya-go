// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { EngineerDetails } from '../src/components/Stage2Details'
import type { Engineer, Plan } from '../src/types'

const engineer = { id: 'E01', start: { address: 'Офис' } } as Engineer
const kernelPlan = { id: 'kernel-plan-1', scenario_id: 'day-1', params: { travel_model: 'kernel' } } as Plan
const rating = {
  score: 4.625,
  count: 2,
  tier: 'good',
  reviews: [
    { stars: 5, comment: 'Аккуратная работа', completion_id: 'c-1', order_id: 'O01', at: '2026-10-19T12:00:00Z', author: 'Анна' },
    { stars: 4, comment: '' },
  ],
}
let root: Root
let host: HTMLDivElement

beforeEach(() => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
})

afterEach(() => {
  act(() => root.unmount())
  host.remove()
  vi.unstubAllGlobals()
})

async function draw(plan = kernelPlan, selected = engineer) {
  await act(async () => {
    root.render(<EngineerDetails engineer={selected} plan={plan} now={null} />)
  })
}

function openReviews() {
  const summary = host.querySelector('summary')!
  act(() => summary.click())
  return host.querySelector('details')!
}

it('reads kernel rating and review history without calling the legacy endpoint', async () => {
  const fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => rating })
  vi.stubGlobal('fetch', fetch)

  await draw()

  expect(fetch).toHaveBeenCalledTimes(1)
  expect(fetch).toHaveBeenCalledWith('/api/queries/rating.engineer', expect.objectContaining({
    method: 'POST',
    body: JSON.stringify({ day_id: 'day-1', plan_id: 'kernel-plan-1', engineer_id: 'E01' }),
  }))
  expect(host.textContent).toContain('Оценка 4.62 · 2 отзыва · хороший')
  expect(host.querySelector('details')!.open).toBe(false)
  expect(openReviews().open).toBe(true)
  expect(host.querySelector('blockquote')?.textContent).toBe('Аккуратная работа')
  expect(host.querySelector('time')?.dateTime).toBe('2026-10-19T12:00:00Z')
  expect(host.querySelector('time')?.textContent).toContain('2026')
  const reviews = host.querySelectorAll('.engineer-reviews-list > li')
  expect(reviews[0].textContent).toContain('O01')
  expect(reviews[0].textContent).toContain('Анна')
  expect(reviews[0].textContent).toContain('Оценка 5 из 5')
  expect(reviews[1].textContent).toContain('Хорошая работа')
  expect(reviews[1].textContent).toContain('Не указана')
  expect(reviews[1].textContent).toContain('Не указан')
  expect(reviews[1].querySelector('blockquote')).toBeNull()
  act(() => host.querySelector('summary')!.click())
  expect(host.querySelector('details')!.open).toBe(false)
  expect(host.querySelector('[role="alert"]')).toBeNull()
})

it('shows an empty kernel history without retaining the previous engineer reviews', async () => {
  const fetch = vi.fn()
    .mockResolvedValueOnce({ ok: true, json: async () => rating })
    .mockResolvedValueOnce({ ok: true, json: async () => ({ score: 4, count: 0, tier: 'lower', reviews: [] }) })
  vi.stubGlobal('fetch', fetch)

  await draw()
  openReviews()
  await draw(kernelPlan, { ...engineer, id: 'E02' })

  expect(host.textContent).toContain('нет отзывов')
  expect(host.textContent).not.toContain('Аккуратная работа')
  expect(host.textContent).not.toContain('Оценка 4.62')
  expect(host.querySelector('[role="alert"]')).toBeNull()
  expect(host.querySelector('details')!.open).toBe(false)
})

it('keeps the legacy rating endpoint for legacy plans', async () => {
  const reviews = rating.reviews.map(({ at, ...review }) => ({ ...review, updated_at: at }))
  const fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ ...rating, reviews }) })
  vi.stubGlobal('fetch', fetch)

  await draw({ ...kernelPlan, id: 'legacy-plan-1', params: { ...kernelPlan.params, travel_model: 'haversine' } })

  expect(fetch).toHaveBeenCalledTimes(1)
  expect(fetch).toHaveBeenCalledWith('/api/plans/legacy-plan-1/engineers/E01/rating', expect.any(Object))
  expect(host.textContent).toContain('Оценка 4.62 · 2 отзыва · хороший')
  expect(openReviews().querySelector('blockquote')?.textContent).toBe('Аккуратная работа')
  expect(host.querySelector('time')?.dateTime).toBe('2026-10-19T12:00:00Z')
})

it('renders every supplied review and labels score-only feedback without inventing metadata', async () => {
  const reviews = [5, 4, 3, 2, 1, 5].map((stars) => ({ stars, comment: ' ' }))
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ ...rating, count: reviews.length, reviews }) }))

  await draw()
  openReviews()

  expect(host.querySelectorAll('.engineer-reviews-list > li')).toHaveLength(6)
  expect(host.querySelectorAll('blockquote, time')).toHaveLength(0)
  expect([...host.querySelectorAll('.engineer-review-label')].map((item) => item.textContent)).toEqual([
    'Отличная работа', 'Хорошая работа', 'Есть замечания', 'Есть замечания', 'Есть замечания', 'Отличная работа',
  ])
  expect([...host.querySelectorAll('dd')].every((item) => ['Не указана', 'Не указан'].includes(item.textContent!))).toBe(true)
})
