// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, it } from 'vitest'

import { setLang } from '../src/i18n/i18n'
import { ReviewNotices, ReviewScore, type DayReview } from '../src/plugins/engineer-app/EngineerFeedback'
import { SavedOrderFeedback } from '../src/components/OrderFeedback'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })
let root: Root | null = null
let host: HTMLDivElement
const review: DayReview = { order_id: '42', stars: 5, comment: 'Спасибо', at: '2026-10-20T12:00:00Z' }

afterEach(() => {
  act(() => root?.unmount())
  host.remove()
  setLang('ru')
})

function mount() {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
}

it('keeps initial reviews quiet, announces multiple updates and removes withdrawn notices', () => {
  mount()
  const render = (reviews: DayReview[] | null) => act(() => root!.render(<ReviewNotices reviews={reviews} />))
  render(null)
  render([review])
  expect(host.textContent).toBe('')
  render(null)
  render([{ ...review, stars: 4 }, { ...review, order_id: '43' }])
  expect(host.querySelectorAll('[role="status"]')).toHaveLength(2)
  expect(host.textContent).toContain('Вам поставили оценку 4 за заявку №42')
  render([])
  expect(host.textContent).toBe('')
})

it('translates rating lines and banners and omits empty comments', () => {
  mount()
  setLang('en')
  act(() => root!.render(<><ReviewScore review={{ ...review, stars: 3, comment: '  ' }} /><SavedOrderFeedback feedback={review} /><ReviewNotices reviews={[]} /></>))
  expect(host.querySelectorAll('.filled')).toHaveLength(3)
  expect(host.querySelector('.ea-review')?.textContent).toContain('Rating 3 out of 5')
  expect(host.querySelector('.ea-review p')).toBeNull()
  expect(host.querySelector('.order-feedback')?.textContent).toContain('Customer rating: 5 out of 5')
  act(() => root!.render(<><ReviewScore review={review} /><SavedOrderFeedback feedback={null} /><ReviewNotices reviews={[review]} /></>))
  expect(host.querySelector('.order-feedback')).toBeNull()
  expect(host.querySelector('[role="status"]')?.textContent).toBe('You received a rating of 5 for order #42')
  expect(host.querySelector('button')?.getAttribute('aria-label')).toBe('Dismiss notification')
})
