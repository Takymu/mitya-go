// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { EngineerDetails } from '../src/components/Stage2Details'
import { setServerDictionaries } from '../src/i18n/i18n'
import type { PluginStatus } from '../src/kernel/types'
import { kernelOf } from '../src/kernel/useKernel'
import { SlotContextProvider } from '../src/slots/Slot'
import type { Engineer, Plan } from '../src/types'
import i18nRu from './fixtures/kernel/i18n-ru.json'

const engineer = { id: 'E01', start: { address: 'Офис' } } as Engineer
const kernelPlan = { id: 'kernel-plan-1', scenario_id: 'day-1', params: { travel_model: 'kernel', plugins: ['rating'] } } as Plan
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
  setServerDictionaries({})
  vi.unstubAllGlobals()
})

async function draw(plan = kernelPlan, selected = engineer, ratingEnabled = true) {
  const kernel = kernelOf({ state: 'on', plugins: [{ enabled: ratingEnabled, manifest: { id: 'rating' } } as PluginStatus] })
  const value = { dayId: plan.scenario_id, planId: plan.id, planVersion: 1, selection: { orders: [], engineers: [] }, at: null, workspace: 'planning' as const }
  await act(async () => {
    root.render(<SlotContextProvider value={value} kernel={kernel}><EngineerDetails engineer={selected} plan={plan} now={null} /></SlotContextProvider>)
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
  expect(reviews[1].querySelector('dl')).toBeNull()
  expect(reviews[1].querySelector('blockquote')).toBeNull()
  act(() => host.querySelector('summary')!.click())
  expect(host.querySelector('details')!.open).toBe(false)
  expect(host.querySelector('[role="alert"]')).toBeNull()
})

it('hides disabled kernel rating without making an unsupported query or retaining reviews', async () => {
  const fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => rating })
  vi.stubGlobal('fetch', fetch)

  await draw(kernelPlan, engineer, false)
  expect(fetch).not.toHaveBeenCalled()
  expect(host.querySelector('.engineer-reviews')).toBeNull()
  expect(host.querySelector('[role="alert"]')).toBeNull()

  await draw()
  expect(fetch).toHaveBeenCalledTimes(1)
  expect(host.textContent).toContain('Оценка 4.62')
  await draw(kernelPlan, engineer, false)
  expect(fetch).toHaveBeenCalledTimes(1)
  expect(host.textContent).not.toContain('Оценка 4.62')
  expect(host.querySelector('.engineer-reviews')).toBeNull()
})

it('does not query a plan without rating while context still has the previous plan plugins', async () => {
  const fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => rating })
  vi.stubGlobal('fetch', fetch)

  await draw()
  expect(fetch).toHaveBeenCalledTimes(1)
  const nextPlan = { ...kernelPlan, id: 'kernel-plan-2', params: { ...kernelPlan.params, plugins: [] } }
  await draw(nextPlan)

  expect(fetch).toHaveBeenCalledTimes(1)
  expect(host.querySelector('.engineer-reviews')).toBeNull()
  expect(host.querySelector('[role="alert"]')).toBeNull()

  await draw(kernelPlan, engineer, false)
  expect(fetch).toHaveBeenCalledTimes(1)
  await draw()
  expect(fetch).toHaveBeenCalledTimes(2)
  expect(host.textContent).toContain('Оценка 4.62')
})

it('shows a translated kernel rating query error instead of its internal key', async () => {
  setServerDictionaries({ ru: i18nRu })
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
    ok: false,
    status: 422,
    json: async () => ({ detail: { reasons: [{ key: 'kernel.query.unknown', params: { name: 'rating.engineer' } }], violations: [] } }),
  }))

  await draw()

  expect(host.querySelector('[role="alert"]')?.textContent).toBe('Запрос «rating.engineer» не найден')
  expect(host.textContent).not.toContain('kernel.query.unknown')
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

it.each(['kernel', 'haversine'])('renders all 49 score-only reviews for %s plans without inventing content', async (travelModel) => {
  const reviews = Array.from({ length: 49 }, (_, index) => ({ stars: index % 5 + 1 }))
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ score: 3.37, count: 49, tier: 'lower', reviews }) }))

  await draw({ ...kernelPlan, params: { ...kernelPlan.params, travel_model: travelModel } })
  openReviews()

  expect(host.querySelector('.engineer-reviews > summary')?.textContent).toBe('Оценка 3.37 · 49 отзывов · базовый')
  const items = [...host.querySelectorAll('.engineer-reviews-list > li')]
  expect(items).toHaveLength(49)
  expect(items.map((item) => item.querySelector('strong')?.textContent)).toEqual(reviews.map((review) => `Оценка ${review.stars} из 5`))
  expect(host.querySelectorAll('dl, blockquote, time')).toHaveLength(0)
  expect(host.querySelectorAll('.engineer-review-label')).toHaveLength(49)
})

it('keeps newest-first backend order and shows only supplied metadata and comments', async () => {
  const reviews = [
    { stars: 5, completion_id: 'newest', order_id: 'O02', at: '2026-10-20T12:00:00Z', author: 'Анна', comment: 'Аккуратная работа' },
    { stars: 4, completion_id: 'older', at: '2026-10-19T12:00:00Z', comment: '' },
    { stars: 3, order_id: 'O01', comment: 'Нужен повторный визит' },
    { stars: 2, author: 'Борис', comment: ' ' },
    { stars: 1, order_id: ' ', at: ' ', author: ' ' },
  ]
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, json: async () => ({ ...rating, count: reviews.length, reviews }) }))

  await draw()
  openReviews()

  const items = [...host.querySelectorAll('.engineer-reviews-list > li')]
  expect(items.map((item) => item.querySelector('strong')?.textContent)).toEqual([
    'Оценка 5 из 5', 'Оценка 4 из 5', 'Оценка 3 из 5', 'Оценка 2 из 5', 'Оценка 1 из 5',
  ])
  expect(items.map((item) => [...item.querySelectorAll('dt')].map((field) => field.textContent))).toEqual([
    ['Заявка', 'Дата', 'Автор'], ['Дата'], ['Заявка'], ['Автор'], [],
  ])
  expect([...host.querySelectorAll('time')].map((time) => time.dateTime)).toEqual(['2026-10-20T12:00:00Z', '2026-10-19T12:00:00Z'])
  expect([...host.querySelectorAll('blockquote')].map((comment) => comment.textContent)).toEqual(['Аккуратная работа', 'Нужен повторный визит'])
  expect(items[0].textContent).toContain('O02')
  expect(items[0].textContent).toContain('Анна')
  expect(items[2].textContent).toContain('O01')
  expect(items[3].textContent).toContain('Борис')
  expect(items[4].textContent).toContain('Оценка 1 из 5')
  expect(items[4].textContent).toContain('Есть замечания')
})
