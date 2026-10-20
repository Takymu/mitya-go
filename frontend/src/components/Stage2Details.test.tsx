// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import { DataContext } from '../data/hooks'
import { createDataStore, type DataStore, type Transport } from '../data/store'
import { fixture, fixtureTransport } from '../data/fixture-transport'
import { kernelDisplay } from '../data/kernel-display'
import { KernelError } from '../kernel/client'
import { tr } from '../i18n/i18n'
import type { Engineer, Order, Plan, Stop } from '../types'
import { EngineerDetails, OrderDetails } from './Stage2Details'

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
  expect(host.querySelector('.order-feedback')?.textContent).toContain('Оценка клиента: 2 из 5')
  expect(host.querySelector('.order-feedback p')?.textContent).toBe('Сохранённый отзыв')
  feedback = null
  await act(async () => {
    revision += 1
    revisionListeners.forEach((listener) => listener())
  })
  expect(host.querySelector('.order-feedback')).toBeNull()
})

it('does not offer the legacy engineer start selector for kernel plans', async () => {
  const engineer = { id: 'E1', start_mode: 'home', start: { address: 'Дом' } } as Engineer
  const plan = { id: 'kernel-plan', scenario_id: 'day', params: { travel_model: 'kernel', plugins: [] } } as unknown as Plan
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)

  await act(async () => root!.render(<EngineerDetails engineer={engineer} plan={plan} now={null} onChange={vi.fn()} />))

  expect(host.querySelector('select')).toBeNull()
  expect(host.textContent).toContain('Дом')
})

it('shows the engineer from the completion fact when an alternative assigns someone else', async () => {
  const plan = { id: 'alternative', scenario_id: 'day', params: { travel_model: 'kernel' }, routes: [{ engineer_id: 'E2' }] } as Plan
  const order = { id: 'order', duration_min: 30, attributes: {} } as Order
  const stop = { start: '09:00', finish: '10:00', locked: false } as Stop
  const engineers = [{ id: 'E1', name: 'Первый инженер' }, { id: 'E2', name: 'Второй инженер' }] as Engineer[]
  const dayRead = { state: 'ready', data: null, error: null }
  const store = {
    revision: () => 0,
    subscribeRevision: () => () => undefined,
    read: () => dayRead,
    subscribe: () => () => undefined,
  } as unknown as DataStore
  query.mockResolvedValue({ completion: { engineer_id: 'E1', at_s: 36000 }, feedback: null })
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)

  await act(async () => root!.render(<DataContext.Provider value={store}>
    <OrderDetails plan={plan} order={order} stop={stop} nearest={null} now={600} busy={false} engineers={engineers} />
  </DataContext.Provider>))

  expect(host.textContent).toContain('Первый инженер')
  expect(host.textContent).not.toContain('Второй инженер')
})

it.each(['today', 'tomorrow'] as const)('recovers a kernel order %s with versioned kernel commands', async (target) => {
  const view = fixture('kernel.plan')
  view.plan!.params.plugins.push('recommendations')
  const display = kernelDisplay(view, null)!
  const order = display.scenario.orders.find((item) => item.id === display.plan.unassigned[0].order_id)!
  const base = fixtureTransport()
  const command = vi.fn(base.command)
  const kernelQuery = vi.fn(async <T,>(name: string, args: Record<string, unknown>): Promise<T> => {
    if (name === 'recommendations.nearest') {
      return { available: true, window: [600, 720], engineer_id: 'E1', start: 620, added_m: 0 } as T
    }
    return base.query<T>(name, args)
  })
  const store = createDataStore({ ...base, command, query: kernelQuery as Transport['query'] })
  query.mockResolvedValue({ completion: null, feedback: null })
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => root!.render(<DataContext.Provider value={store}>
    <OrderDetails plan={display.plan} order={order} nearest={null} now={540} busy={false} onChange={async (work) => { await work() }} />
  </DataContext.Provider>))

  expect(kernelQuery).toHaveBeenCalledWith('recommendations.nearest', expect.objectContaining({ day_id: view.day.id, plan_id: view.plan!.id, order_id: order.id, at: 540 }))
  const recovery = host.querySelector('details')!
  act(() => recovery.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click())
  const buttons = [...recovery.querySelectorAll<HTMLButtonElement>('button')]
  const button = target === 'today' ? buttons[0] : buttons.at(-1)!
  expect(button.disabled).toBe(false)
  await act(async () => button.click())

  expect(kernelQuery).toHaveBeenCalledWith('recommendations.nearest', expect.objectContaining({ day_id: view.day.id, plan_id: view.plan!.id, order_id: order.id, at: 540 }))
  expect(command).toHaveBeenCalledWith(expect.objectContaining({
    name: `recommendations.${target}`, day_id: view.day.id, plan_id: view.plan!.id, expected_version: view.plan!.version,
    args: { order_id: order.id, agreed: true, ...(target === 'today' ? { window: [600, 720] } : {}) }, at: 540,
  }), expect.any(String))
  if (target === 'today') {
    expect(command).toHaveBeenCalledWith(expect.objectContaining({ name: 'customer-confirmation.confirm', args: { order_id: order.id, at_min: 620 } }), expect.any(String))
  }
})

it.each(['outside-pool', 'query-error', 'command-error', 'no-today'] as const)('handles kernel recovery %s without a legacy request', async (state) => {
  const view = fixture('kernel.plan')
  view.plan!.params.plugins.push('recommendations')
  const display = kernelDisplay(view, null)!
  const order = display.scenario.orders.find((item) => item.id === display.plan.unassigned[0].order_id)!
  const base = fixtureTransport()
  let failed = state === 'query-error'
  const kernelQuery: Transport['query'] = async <T,>(name: string, args: Record<string, unknown>) => {
    if (name === 'recommendations.nearest') {
      if (failed) throw new KernelError(503)
      return {
        available: state === 'command-error', window: [600, 720], start: 620,
        message: { key: state === 'outside-pool' ? 'recommendations.not-displaced' : 'ui.recovery.today.none', params: {} },
      } as T
    }
    return base.query<T>(name, args)
  }
  const command = vi.fn(base.command)
  if (state === 'command-error') command.mockRejectedValueOnce(new KernelError(409))
  const store = createDataStore({ ...base, query: kernelQuery, command })
  query.mockResolvedValue({ completion: null, feedback: null })
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => root!.render(<DataContext.Provider value={store}>
    <OrderDetails plan={display.plan} order={order} nearest={null} now={540} busy={false} />
  </DataContext.Provider>))
  const recovery = host.querySelector('details')!
  if (state === 'outside-pool') {
    expect(recovery.querySelector('input')).toBeNull()
    expect(recovery.querySelector('button')).toBeNull()
  } else {
    if (state === 'query-error') {
      expect(recovery.querySelector('[role="alert"]')).not.toBeNull()
      expect(recovery.querySelector('input')).toBeNull()
      failed = false
      await act(async () => recovery.querySelector<HTMLButtonElement>('button')!.click())
    }
    act(() => recovery.querySelector<HTMLInputElement>('input[type="checkbox"]')!.click())
    const button = [...recovery.querySelectorAll<HTMLButtonElement>('button')].find((item) => item.textContent === tr('ui.planning.recovery.tomorrow'))!
    expect(button.disabled).toBe(false)
    await act(async () => button.click())
    expect(command).toHaveBeenCalledWith(expect.objectContaining({ name: 'recommendations.tomorrow' }), expect.any(String))
    if (state === 'command-error') {
      expect(recovery.querySelector('[role="alert"]')).not.toBeNull()
      expect(command).toHaveBeenCalledTimes(1)
    }
  }
})

it('hides recovery when the kernel plan has no recommendations plugin', async () => {
  const display = kernelDisplay(fixture('kernel.plan'), null)!
  const order = display.scenario.orders.find((item) => item.id === display.plan.unassigned[0].order_id)!
  query.mockResolvedValue({ completion: null, feedback: null })
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => root!.render(<DataContext.Provider value={createDataStore(fixtureTransport())}>
    <OrderDetails plan={display.plan} order={order} nearest={null} now={540} busy={false} />
  </DataContext.Provider>))

  expect([...host.querySelectorAll('summary')].some((summary) => summary.textContent === tr('ui.planning.recovery.title'))).toBe(false)
  expect(host.textContent).not.toContain(tr('ui.planning.recovery.tomorrow'))
})
