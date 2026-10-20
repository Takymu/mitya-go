// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it } from 'vitest'

import { setLang } from '../src/i18n/i18n'
import { OrderTimeline } from '../src/inspector/OrderTimeline'
import type { FieldStatus, Visit } from '../src/kernel/types'
import type { Order, Stop } from '../src/types'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

const order = { id: 'A', attributes: {} } as Order
const stop = { departure: '09:35', arrival: '09:55', start: '10:10', finish: '11:00', travel_min: 15, wait_min: 15 } as Stop
let root: Root | null = null
let host: HTMLDivElement | null = null

function render(now: number | null, execution?: { visit?: Visit; status?: FieldStatus }, overrides: Partial<Order> = {}, visit: Stop | null = stop) {
  act(() => setLang('ru'))
  if (!host) {
    host = document.createElement('div')
    document.body.append(host)
    root = createRoot(host)
  }
  act(() => root!.render(<OrderTimeline order={{ ...order, ...overrides }} stop={visit ?? undefined} engineer="Иванова" now={now} execution={execution} />))
  return host
}

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
})

describe('order timeline', () => {
  it('shows all validator stages, explicit departure, engineer and waiting in Planning', () => {
    const view = render(null)
    expect([...view.querySelectorAll('.order-timeline-label')].map((element) => element.textContent)).toEqual([
      'Принята', 'Назначена', 'Инженер выехал', 'Прибыл', 'Начал работу', 'Закончил',
    ])
    expect([...view.querySelectorAll('time')].map((element) => element.textContent)).toEqual(['09:35', '09:55', '10:10', '11:00'])
    expect(view.textContent).toContain('Иванова')
    expect(view.textContent).toContain('Ожидание 15 мин')
    expect(view.querySelector('[aria-current]')).toBeNull()
    expect(view.querySelectorAll('.planned')).toHaveLength(4)
  })

  it.each([
    [9 * 60, 'Назначена', 4],
    [9 * 60 + 40, 'Инженер выехал', 3],
    [10 * 60, 'Прибыл', 2],
    [10 * 60 + 30, 'Начал работу', 1],
    [11 * 60, 'Закончил', 0],
  ])('highlights the simulated stage at minute %i', (now, label, future) => {
    const view = render(now)
    expect(view.querySelector('[aria-current="step"] .order-timeline-label')?.textContent).toBe(label)
    expect(view.querySelectorAll('.future')).toHaveLength(future)
  })

  it('uses field timestamps and does not complete work from the inferred actual finish', () => {
    const visit = { order_id: 'A', depart: 580, arrive: 605, start: 620, finish: 620, finished: false } as Visit
    const view = render(900, { visit, status: { order_id: 'A', status: 'started', t_s: 620 * 60 } })
    expect(view.querySelector('[aria-current="step"] .order-timeline-label')?.textContent).toBe('Начал работу')
    expect([...view.querySelectorAll('time')].map((element) => element.textContent)).toEqual(['09:40', '10:05', '10:20', '11:00'])
    expect(view.querySelectorAll('.future')).toHaveLength(1)
    expect(view.textContent).toContain('Ожидание 15 мин')
    render(900, { visit: { ...visit, finish: 675, finished: true } })
    expect(view.querySelector('[aria-current="step"] .order-timeline-label')?.textContent).toBe('Закончил')
    expect(view.querySelector('li:last-child time')?.textContent).toBe('11:15')
  })

  it('keeps execution at assignment until a field status arrives', () => {
    const view = render(900, {})
    expect(view.querySelector('[aria-current="step"] .order-timeline-label')?.textContent).toBe('Назначена')
    expect(view.querySelectorAll('.future')).toHaveLength(4)
  })

  it('shows only the known field time when the status poll arrives before actual visits', () => {
    const view = render(900, { status: { order_id: 'A', status: 'started', t_s: 620 * 60 } })
    expect(view.querySelector('[aria-current="step"] .order-timeline-label')?.textContent).toBe('Начал работу')
    const stages = [...view.querySelectorAll('li')]
    expect(stages[2].querySelector('time')).toBeNull()
    expect(stages[3].querySelector('time')).toBeNull()
    expect(stages[4].querySelector('time')?.textContent).toBe('10:20')
    expect(stages[5].className).toBe('future')
    expect(stages[5].querySelector('time')?.textContent).toBe('11:00')
  })

  it('shows cancellation and unplaced states without visit stages', () => {
    const view = render(null, undefined, { attributes: { cancelled_at: '10:05' } }, null)
    expect(view.querySelector('li:last-child')?.textContent).toContain('Отменена')
    expect(view.querySelector('li:last-child time')?.textContent).toBe('10:05')
    render(null, undefined, {}, null)
    expect(view.querySelector('li:last-child')?.textContent).toBe('Не размещена')
  })

  it('omits unreached visit stages after cancellation before departure', () => {
    const view = render(900, undefined, { attributes: { cancelled_at: '09:20' } })
    expect([...view.querySelectorAll('.order-timeline-label')].map((element) => element.textContent)).toEqual(['Принята', 'Назначена', 'Отменена'])
    expect(view.querySelector('[aria-current="step"] .order-timeline-label')?.textContent).toBe('Отменена')
  })
})
