// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import { DataContext } from '../data/hooks'
import type { DataStore } from '../data/store'
import type { Order, Plan, Stop } from '../types'
import { OrderDetails } from './Stage2Details'

const { query } = vi.hoisted(() => ({ query: vi.fn() }))
vi.mock('../kernel/client', async (importOriginal) => ({ ...await importOriginal<typeof import('../kernel/client')>(), query }))
vi.mock('../api', () => ({ api: {} }))
Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

let root: Root | null = null
let host: HTMLDivElement

afterEach(() => {
  act(() => root?.unmount())
  host.remove()
  query.mockReset()
})

it('refreshes early completion on live polling and invalidation without replacing a review draft', async () => {
  let revision = 0
  const revisionListeners = new Set<() => void>()
  const dayListeners = new Set<() => void>()
  let dayView = { state: 'ready', data: { at_s: 32400 }, error: null }
  const store = {
    revision: () => revision,
    subscribeRevision: (listener: () => void) => { revisionListeners.add(listener); return () => revisionListeners.delete(listener) },
    read: () => dayView,
    subscribe: (_key: string, listener: () => void) => { dayListeners.add(listener); return () => dayListeners.delete(listener) },
  } as unknown as DataStore
  const plan = { id: 'plan', scenario_id: 'day', params: { travel_model: 'kernel' } } as Plan
  const order = { id: 'order', duration_min: 30, attributes: {} } as Order
  const stop = { start: '09:00', finish: '12:00', locked: false } as Stop
  let completed = false
  let feedback: { stars: number; comment: string } | null = null
  query.mockImplementation(async () => ({
    completion: completed ? { engineer_id: 'engineer', at_s: 33000 } : null,
    feedback,
  }))
  const render = (now: number) => <DataContext.Provider value={store}>
    <OrderDetails plan={plan} order={order} stop={stop} nearest={null} now={now} busy={false} />
  </DataContext.Provider>
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => root!.render(render(540)))
  const stars = () => [...host.querySelectorAll<HTMLButtonElement>('.rating-stars button')]
  expect(stars()[3].disabled).toBe(true)
  completed = true
  await act(async () => {
    dayView = { state: 'ready', data: { at_s: 32400 }, error: null }
    dayListeners.forEach((listener) => listener())
  })
  expect(stars()[3].disabled).toBe(false)
  act(() => stars()[3].click())
  expect(stars()[3].getAttribute('aria-pressed')).toBe('true')
  feedback = { stars: 2, comment: 'Сохранённый отзыв' }
  await act(async () => {
    revision += 1
    revisionListeners.forEach((listener) => listener())
  })
  expect(query).toHaveBeenCalledTimes(3)
  expect(stars()[3].getAttribute('aria-pressed')).toBe('true')
})
