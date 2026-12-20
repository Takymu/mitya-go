// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import { OrderDetails } from '../src/components/Stage2Details'
import type { Order, Plan, Stop } from '../src/types'

const order = { id: 'A', attributes: {} } as Order
const stop = { order_id: 'A', start: '10:00', finish: '11:00' } as Stop
const plan = { id: 'kernel-plan', scenario_id: 'kernel-day', params: { travel_model: 'kernel' }, routes: [{ engineer_id: 'e1', stops: [stop] }] } as Plan
let root: Root
let host: HTMLDivElement

afterEach(() => {
  act(() => root.unmount())
  host.remove()
  vi.unstubAllGlobals()
})

it('saves and withdraws a completed kernel order review through execution facts', async () => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  const calls: string[] = []
  let feedback: { stars: number; comment: string } | null = null
  vi.stubGlobal('fetch', vi.fn(async (url: string, options: RequestInit) => {
    calls.push(url)
    if (url === '/api/queries/execution-facts.completion') {
      return { ok: true, json: async () => ({ completion: { engineer_id: 'e1', order_id: 'A', status: 'finished', at_s: 660 * 60 }, feedback }) }
    }
    if (url === '/api/commands') {
      const body = JSON.parse(String(options.body))
      if (body.name === 'execution-facts.feedback') {
        feedback = { stars: body.args.stars, comment: body.args.comment }
      } else if (body.name === 'execution-facts.withdraw') {
        feedback = null
      }
      return { ok: true, json: async () => ({ seq: 1, day_id: 'kernel-day', plan_id: null, version: null, result: {} }) }
    }
    return { ok: false, status: 404, json: async () => ({ detail: 'План не найден' }) }
  }))
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)

  await act(async () => root.render(<OrderDetails order={order} plan={plan} stop={stop} nearest={null} now={720} busy={false} />))
  expect(host.querySelector('[role="alert"]')).toBeNull()
  expect(host.textContent).toContain('Выполнил')

  await act(async () => [...host.querySelectorAll('button')].find((button) => button.textContent === 'Подтвердить выполнение и сохранить отзыв')!.click())
  expect(feedback).toEqual({ stars: 5, comment: '' })
  expect(host.textContent).toContain('Отозвать отзыв')
  expect(host.querySelector('.order-feedback')?.textContent).toContain('Оценка клиента: 5 из 5')

  await act(async () => [...host.querySelectorAll('button')].find((button) => button.textContent === 'Отозвать отзыв')!.click())
  expect(feedback).toBeNull()
  expect(host.querySelector('.order-feedback')).toBeNull()
  expect(calls.every((url) => url.startsWith('/api/queries/') || url === '/api/commands')).toBe(true)

  await act(async () => root.render(<OrderDetails order={order} plan={plan} stop={stop} nearest={null} now={720} busy={false} reviewDisabled />))
  expect([...host.querySelectorAll('button')].find((button) => button.textContent === 'Подтвердить выполнение и сохранить отзыв')!.disabled).toBe(true)
})

it('confirms an unfinished kernel order before saving its review', async () => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  const calls: string[] = []
  const commands: { name: string; day_id: string; at: number; args: { order_id: string } }[] = []
  let completed = false
  let feedback: { stars: number; comment: string } | null = null
  vi.stubGlobal('fetch', vi.fn(async (url: string, options: RequestInit) => {
    calls.push(url)
    if (url === '/api/queries/execution-facts.completion') {
      return { ok: true, json: async () => ({ completion: completed ? { engineer_id: 'e1', order_id: 'A', status: 'finished', at_s: 660 * 60 } : null, feedback }) }
    }
    if (url === '/api/commands') {
      const body = JSON.parse(String(options.body))
      commands.push(body)
      if (body.name === 'execution-facts.complete') {
        completed = true
      } else if (body.name === 'execution-facts.feedback') {
        feedback = { stars: body.args.stars, comment: body.args.comment }
      }
      return { ok: true, json: async () => ({ seq: commands.length, day_id: 'kernel-day', plan_id: null, version: null, result: {} }) }
    }
    return { ok: false, status: 404, json: async () => ({ detail: 'План не найден' }) }
  }))
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)

  await act(async () => root.render(<OrderDetails order={order} plan={plan} stop={stop} nearest={null} now={720.6} busy={false} />))
  await act(async () => [...host.querySelectorAll('button')].find((button) => button.textContent === 'Подтвердить выполнение и сохранить отзыв')!.click())

  expect(commands.map((call) => call.name)).toEqual(['execution-facts.complete', 'execution-facts.feedback'])
  expect(commands[0]).toMatchObject({ day_id: 'kernel-day', at: 720, args: { order_id: 'A' } })
  expect(feedback).toEqual({ stars: 5, comment: '' })
  expect(host.textContent).toContain('Отозвать отзыв')
  expect(calls.every((url) => url.startsWith('/api/queries/') || url === '/api/commands')).toBe(true)
})
