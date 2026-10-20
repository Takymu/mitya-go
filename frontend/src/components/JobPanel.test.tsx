// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'

import { api } from '../api'
import { kernelDisplay } from '../data/kernel-display'
import { fixture } from '../data/fixture-transport'
import { JobPanel } from './JobPanel'

const { query } = vi.hoisted(() => ({ query: vi.fn(async () => [{
  engineer_id: 'E10', feasible: true, reason: null, cause: null, position: 0,
  arrive: 600, start: 600, added_m: 100, donor_removed_m: 0, total_delta_m: 100,
  shifted: [], preview: { E10: ['O01'] }, rating: null,
}]) }))
vi.mock('../kernel/client', async (importOriginal) => ({ ...await importOriginal<typeof import('../kernel/client')>(), query }))
vi.mock('../shell/ObjectCommands', () => ({ useObjectAction: () => ({ request: null, consume: () => false }) }))
vi.mock('../i18n/I18nProvider', () => ({ useT: () => (key: string) => key }))
vi.mock('../colors', () => ({ useEngineerColor: () => () => 'currentColor' }))
vi.mock('../inspector/OrderTags', () => ({ OrderTags: () => null }))
vi.mock('../inspector/OrderTimeline', () => ({ OrderStatusSection: () => null }))
vi.mock('./Stage2Details', () => ({ OrderDetails: () => null }))
vi.mock('./KernelFactors', () => ({ KernelFactors: () => null }))
Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

it('clears the map preview when transfer is cancelled with a candidate focused', async () => {
  const display = kernelDisplay(fixture('kernel.plan'), null)!
  const orderId = display.plan.routes[0].stops.find((stop) => !stop.locked)!.order_id
  const onPreview = vi.fn()
  const host = document.createElement('div')
  const root = createRoot(host)
  act(() => root.render(<JobPanel plan={display.plan} scenario={display.scenario} orderId={orderId} change={null} busy={false} onChange={async () => undefined} onGoToOrder={() => undefined} onSelectEngineer={() => undefined} onPreview={onPreview} onAssign={async () => ({ ok: true, text: '' })} />))

  await act(async () => host.querySelector<HTMLButtonElement>('.job-transfer-trigger')!.click())
  const candidate = host.querySelector<HTMLButtonElement>('.cand-main')!
  act(() => candidate.dispatchEvent(new FocusEvent('focusin', { bubbles: true })))
  expect(onPreview.mock.lastCall?.[0]).toMatchObject({ engineerId: 'E10' })

  act(() => host.querySelector<HTMLButtonElement>('.job-transfer-actions .ghost')!.click())
  expect(onPreview.mock.lastCall?.[0]).toBeNull()

  act(() => root.unmount())
})

it('does not request a legacy nearest window for an unassigned kernel order', async () => {
  const display = kernelDisplay(fixture('kernel.plan'), null)!
  const orderId = display.plan.unassigned[0].order_id
  const nearest = vi.spyOn(api, 'nearest').mockResolvedValue({ available: false, text: '', window_start: null, window_end: null, engineer_id: null, start: null })
  const host = document.createElement('div')
  const root = createRoot(host)
  await act(async () => root.render(<JobPanel plan={display.plan} scenario={display.scenario} orderId={orderId} change={null} busy={false} onGoToOrder={() => undefined} onSelectEngineer={() => undefined} onPreview={() => undefined} onAssign={async () => ({ ok: true, text: '' })} />))

  expect(nearest).not.toHaveBeenCalled()

  act(() => root.unmount())
  nearest.mockRestore()
})
