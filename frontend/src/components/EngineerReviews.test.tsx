// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import { EngineerReviews, type Review } from './EngineerReviews'

const { runCommand } = vi.hoisted(() => ({ runCommand: vi.fn() }))
vi.mock('../commands/registry', () => ({ runCommand }))
Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

let root: Root | null = null
let host: HTMLDivElement

afterEach(() => {
  act(() => root?.unmount())
  host.remove()
  runCommand.mockReset()
})

const past = {
  id: 'И-2026-25512',
  work_type: 'Подключение',
  task: 'Конвергенция абонента',
  address: 'Москва, Волгоградский проспект, 128к5',
  lat: 55.7,
  lon: 37.78,
  date: '2026-09-12',
  planned_min: 70,
  actual_min: 82,
  arrive: '10:05',
  finish: '11:27',
  result: 'Подключено, скорость в норме',
}

function render(reviews: Review[]) {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  act(() => root!.render(<EngineerReviews reviews={reviews} error="">рейтинг</EngineerReviews>))
}

it('names the work type, order number and date of every past review', () => {
  render([{ stars: 5, past }, { stars: 4 }])

  const headings = [...host.querySelectorAll<HTMLButtonElement>('.engineer-review-order')]
  expect(headings.map((button) => button.textContent)).toEqual(['Подключение · И-2026-25512 · 12 сент.'])
  expect(headings[0].getAttribute('aria-expanded')).toBe('false')
  expect(host.querySelector('.past-order')).toBeNull()
})

it('opens the past order with the address, time on site and a map action', () => {
  render([{ stars: 4, past }])
  const heading = host.querySelector<HTMLButtonElement>('.engineer-review-order')!

  act(() => heading.click())

  const card = host.querySelector('.past-order')!
  const rows = Object.fromEntries([...card.querySelectorAll('dl > div')].map((row) => [row.querySelector('dt')!.textContent, row.querySelector('dd')!.textContent]))
  expect(heading.getAttribute('aria-expanded')).toBe('true')
  expect(rows).toEqual({
    Адрес: past.address,
    Дата: '12 сентября 2026 г.',
    Работы: 'Подключение, Конвергенция абонента',
    'На месте': '82 мин, по норме 70 мин',
    Прибыл: '10:05',
    Закончил: '11:27',
    Итог: past.result,
  })
  act(() => card.querySelector<HTMLButtonElement>('button')!.click())
  expect(runCommand).toHaveBeenCalledWith('object.address.map', { address: past.address, point: [55.7, 37.78] })

  act(() => heading.click())
  expect(host.querySelector('.past-order')).toBeNull()
})
