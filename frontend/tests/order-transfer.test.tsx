// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { JobPanel } from '../src/components/JobPanel'
import { setServerDictionaries } from '../src/i18n/i18n'
import * as kernelClient from '../src/kernel/client'
import type { Plan, Scenario } from '../src/types'

vi.mock('../src/components/KernelFactors', () => ({ KernelFactors: () => null }))
vi.mock('../src/components/Stage2Details', () => ({ OrderDetails: () => null }))
vi.mock('../src/inspector/OrderTags', () => ({ OrderTags: () => null }))

const scenario = {
  region: 'demo',
  office: { address: 'Офис', lat: 55.7, lon: 37.6 },
  engineers: [
    { id: 'E1', name: 'Иванова', skills: ['local'], transport: 'car', shift_start: '09:00', shift_end: '18:00', start: { address: 'Офис', lat: 55.7, lon: 37.6 } },
    { id: 'E2', name: 'Петров', skills: ['local'], transport: 'car', shift_start: '09:00', shift_end: '18:00', start: { address: 'Офис', lat: 55.7, lon: 37.6 } },
    { id: 'E3', name: 'Сидоров', skills: ['local'], transport: 'car', shift_start: '09:00', shift_end: '18:00', start: { address: 'Офис', lat: 55.7, lon: 37.6 } },
  ],
  orders: [{ id: 'V1', address: 'Тестовая 1', district: 'Центр', skill: 'local', work_type: 'Подключение', duration_min: 60, window_start: '10:00', window_end: '12:00', priority: 'normal', priority_tier: 2, required_transport: null, attributes: {} }],
} as Scenario

const plan = {
  id: 'P1',
  routes: [{ engineer_id: 'E1', stops: [{ order_id: 'V1', seq: 1, arrival: '10:00', start: '10:00', finish: '11:00', departure: '11:00', wait_min: 0, late_min: 0, locked: false }], distance_km: 4 }],
  unassigned: [],
  explanations: {},
  metrics: {},
} as unknown as Plan

const mounted: Array<{ root: ReturnType<typeof createRoot>; host: HTMLElement }> = []

afterEach(async () => {
  for (const { root, host } of mounted.splice(0)) {
    await act(async () => root.unmount())
    host.remove()
  }
  vi.restoreAllMocks()
  setServerDictionaries({})
})

describe('order transfer', () => {
  it('shows arrival and blocked reason, then transfers only after explicit confirmation', async () => {
    ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
    setServerDictionaries({ ru: { reachability: { 'no-room': 'Нет места в маршруте' } } })
    vi.spyOn(kernelClient, 'query').mockResolvedValue([
      { engineer_id: 'E2', feasible: true, reason: null, cause: null, position: 1, arrive: 650, start: 650, added_m: 1200, donor_removed_m: 0, total_delta_m: 1200, shifted: [], preview: {}, rating: null },
      { engineer_id: 'E3', feasible: false, reason: { key: 'reachability.no-room' }, cause: null, position: null, arrive: null, start: null, added_m: null, donor_removed_m: 0, total_delta_m: null, shifted: [], preview: {}, rating: null },
    ])
    let finish!: (outcome: { ok: boolean; text: string }) => void
    const onAssign = vi.fn(() => new Promise<{ ok: boolean; text: string }>((resolve) => { finish = resolve }))
    const host = document.createElement('div')
    document.body.append(host)
    const root = createRoot(host)
    mounted.push({ root, host })

    await act(async () => root.render(<JobPanel plan={plan} scenario={scenario} orderId="V1" change={null} busy={false} onGoToOrder={() => undefined} onSelectEngineer={() => undefined} onPreview={() => undefined} onAssign={onAssign} />))
    await act(async () => { host.querySelector<HTMLButtonElement>('.job-transfer-trigger')!.click() })
    await act(async () => { await Promise.resolve() })

    expect(host.textContent).toContain('Приедет в 10:50')
    expect(host.textContent).toContain('Сидоров')
    expect(host.textContent).toContain('Нет места')
    expect(host.querySelector('.cand-dock .job-transfer-actions')).not.toBeNull()
    expect(host.querySelector('.panel-scroll .job-transfer-actions')).toBeNull()
    const confirm = [...host.querySelectorAll('button')].find((button) => button.textContent === 'Подтвердить передачу')!
    expect(confirm.disabled).toBe(true)
    await act(async () => { host.querySelector<HTMLButtonElement>('.cand.ok .cand-main')!.click() })
    expect(onAssign).not.toHaveBeenCalled()
    expect(confirm.disabled).toBe(false)
    await act(async () => { confirm.click(); await Promise.resolve() })
    expect(onAssign).toHaveBeenCalledWith('V1', 'E2', 1)
    expect(host.querySelector<HTMLButtonElement>('.cand.ok .cand-main')?.disabled).toBe(true)
    expect([...host.querySelectorAll('button')].find((button) => button.textContent === 'Отмена')?.disabled).toBe(true)
    await act(async () => { finish({ ok: true, text: 'Заявка передана' }) })
    expect(host.querySelector('.cands')).toBeNull()
    expect(host.textContent).toContain('Заявка передана')
  })
})
