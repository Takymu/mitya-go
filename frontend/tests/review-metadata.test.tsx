// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it } from 'vitest'

import { EngineerReviews, type Review } from '../src/components/EngineerReviews'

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
})

function draw(reviews: Review[]) {
  act(() => root.render(<EngineerReviews reviews={reviews} error="">Отзывы</EngineerReviews>))
  act(() => host.querySelector('summary')!.click())
  return [...host.querySelectorAll('.engineer-reviews-list > li')]
}

it('omits empty metadata without hiding scores or review text', () => {
  const rows = draw([
    { stars: 5, comment: '' },
    { stars: 4, comment: 'Спасибо', order_id: null, at: null, author: null },
    { stars: 3, comment: '', order_id: ' ', at: ' ', updated_at: '', author: '\t' },
  ])

  expect(rows).toHaveLength(3)
  expect(host.querySelector('dl')).toBeNull()
  expect(rows[0].textContent).toContain('Оценка 5 из 5')
  expect(rows[0].textContent).toContain('Отличная работа')
  expect(rows[1].querySelector('blockquote')?.textContent).toBe('Спасибо')
  expect(rows[2].textContent).toContain('Есть замечания')
  expect(host.textContent).not.toContain('Не указан')
})

it('shows each supplied field independently and supports the legacy review date', () => {
  const rows = draw([
    { stars: 5, comment: '', order_id: 'O01' },
    { stars: 4, comment: '', at: '2026-10-19T12:00:00Z' },
    { stars: 3, comment: '', author: 'Анна' },
    { stars: 5, comment: 'Всё готово', order_id: 'O02', updated_at: '2026-10-18T12:00:00Z', author: 'Иван' },
  ])

  expect(rows.map((row) => [...row.querySelectorAll('dt')].map((field) => field.textContent))).toEqual([
    ['Заявка'], ['Дата'], ['Автор'], ['Заявка', 'Дата', 'Автор'],
  ])
  expect(rows[0].querySelector('dd')?.textContent).toBe('O01')
  expect(rows[1].querySelector('time')?.dateTime).toBe('2026-10-19T12:00:00Z')
  expect(rows[2].querySelector('dd')?.textContent).toBe('Анна')
  expect(rows[3].querySelector('time')?.dateTime).toBe('2026-10-18T12:00:00Z')
  expect(rows[3].textContent).toContain('O02')
  expect(rows[3].textContent).toContain('Иван')
  expect(rows[3].querySelector('blockquote')?.textContent).toBe('Всё готово')
})

it('shows the clock time alongside the review date', () => {
  const timestamp = '2026-08-17T14:35:27+03:00'
  const rows = draw([{ stars: 5, at: timestamp }])

  expect(rows[0].querySelector('time')?.dateTime).toBe(timestamp)
  expect(rows[0].querySelector('time')?.textContent).toBe(new Intl.DateTimeFormat('ru', { dateStyle: 'medium', timeStyle: 'short' }).format(new Date('2026-08-17T14:35:27')))
  expect(rows[0].querySelector('time')?.textContent).toContain('14:35')
})
