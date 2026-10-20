// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { OrderDetails } from '../src/components/Stage2Details'
import { api } from '../src/api'
import type { Order, Plan } from '../src/types'

const completion = { id: 'completed-a', engineer_name: 'Инженер', finished_at: '11:00' }
const order = { id: 'A', attributes: {} } as Order
const plan = { id: 'p1', params: {} } as Plan
let root: Root
let host: HTMLDivElement

beforeEach(() => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  vi.spyOn(api, 'completion').mockResolvedValue({ completion, feedback: { stars: 1, comment: 'Old review' } })
})

afterEach(() => {
  act(() => root.unmount())
  host.remove()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

async function draw(busy = false) {
  await act(async () => {
    root.render(<OrderDetails order={order} plan={plan} nearest={null} now={720} busy={busy} />)
  })
}

function withdrawButton() {
  return [...host.querySelectorAll('button')].find((button) => button.textContent === 'Отозвать отзыв')
}

it('withdraws a saved review and keeps the completion visible', async () => {
  const fetch = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ feedback: null }) })
  vi.stubGlobal('fetch', fetch)
  await draw()
  const button = withdrawButton()
  expect(button).toBeDefined()
  expect(host.querySelector('.order-feedback')?.textContent).toContain('Оценка клиента: 1 из 5')

  await act(async () => button!.click())

  expect(fetch).toHaveBeenCalledWith('/api/completions/completed-a/feedback', expect.objectContaining({ method: 'DELETE' }))
  expect(withdrawButton()).toBeUndefined()
  expect(host.querySelector('.order-feedback')).toBeNull()
  expect(host.textContent).toContain('Выполнил Инженер, окончание 11:00.')
  expect(host.textContent).toContain('Отзыв отозван')
  expect(host.querySelector('textarea')!.value).toBe('')
  expect(host.querySelector('[aria-label="5 из 5"]')!.getAttribute('aria-pressed')).toBe('true')
  expect(host.textContent).toContain('Подтвердить выполнение и сохранить отзыв')
})

it('keeps the review when withdrawal fails and disables the action while busy', async () => {
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 409, json: async () => ({ detail: 'Нет связи' }) }))
  await draw(true)
  expect(withdrawButton()).toBeDefined()
  expect(withdrawButton()!.disabled).toBe(true)
  await draw()
  await act(async () => withdrawButton()!.click())
  expect(host.querySelector('[role="alert"]')!.textContent).toBe('Нет связи')
  expect(withdrawButton()!.disabled).toBe(false)
  expect(host.querySelector('textarea')!.value).toBe('Old review')
  expect(host.querySelector('.order-feedback p')?.textContent).toBe('Old review')
})
