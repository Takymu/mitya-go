import { describe, expect, it } from 'vitest'

import { orderStatus, orderStatusLabel, visitSteps } from '../src/order-status'
import type { Stop } from '../src/types'

const stop = (over: Partial<Stop> = {}): Stop =>
  ({ order_id: 'A', departure: '09:40', arrival: '10:00', wait_min: 0, start: '10:00', finish: '11:00', late_min: 0, ...over }) as Stop

const labelAt = (now: number | null, over: Partial<Stop> = {}, cancelled = false) => orderStatusLabel(orderStatus(stop(over), now, cancelled))

describe('order status', () => {
  it('says Назначена in a plan draft', () => {
    expect(labelAt(null)).toBe('Назначена')
    expect(visitSteps(stop(), null)[0].label).toBe('Назначена')
  })

  it('follows the visit with the BK words during the simulation', () => {
    expect(labelAt(9 * 60)).toBe('Отправлена')
    expect(labelAt(9 * 60 + 50)).toBe('В пути')
    expect(labelAt(10 * 60 + 30)).toBe('В работе')
    expect(labelAt(11 * 60)).toBe('Выполнена')
    expect(visitSteps(stop(), 9 * 60).map((step) => step.label)).toEqual(['Отправлена', 'В пути', 'В работе', 'Выполнена'])
  })

  it('says Просрочена once the window has closed before the work started', () => {
    const late = { arrival: '10:30', start: '10:30', finish: '11:30', late_min: 30 }
    expect(labelAt(9 * 60 + 50, late)).toBe('В пути')
    expect(labelAt(10 * 60 + 10, late)).toBe('Просрочена')
    expect(labelAt(10 * 60 + 40, late)).toBe('В работе')
  })

  it('says Отменена for a cancelled order at any time', () => {
    expect(labelAt(9 * 60, {}, true)).toBe('Отменена')
    expect(labelAt(null, {}, true)).toBe('Отменена')
  })
})
