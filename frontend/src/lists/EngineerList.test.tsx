// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'

import type { Engineer, Scenario } from '../types'
import { EngineerList } from './EngineerList'

const { query } = vi.hoisted(() => ({ query: vi.fn(async () => ({ score: 4.75, count: 4, tier: 'excellent' })) }))
vi.mock('../kernel/client', async (importOriginal) => ({ ...await importOriginal<typeof import('../kernel/client')>(), query }))
vi.mock('../slots/Slot', async (importOriginal) => ({
  ...await importOriginal<typeof import('../slots/Slot')>(),
  useSlotContext: () => ({ props: { dayId: 'day' }, kernel: { enabled: () => true } }),
}))
vi.mock('../geo', async (importOriginal) => ({
  ...await importOriginal<typeof import('../geo')>(),
  startPlaces: (scenario: Scenario) => [{ key: 'office', kind: 'office', address: 'Офис', point: null, engineers: scenario.engineers }],
}))
vi.mock('../shell/useObjectContextMenu', () => ({ useObjectContextMenu: () => ({ handlers: {}, menu: null }) }))
vi.mock('../colors', () => ({ useEngineerColor: () => () => 'var(--signal)' }))
vi.mock('../components/MiniSchedule', () => ({ MiniSchedule: () => null }))
Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

it('uses day rating in the engineer list before any plan is opened', async () => {
  const engineer = {
    id: 'engineer', name: 'Инженер', rating_score: 0, rating_count: 0,
    reserve: false, transport: 'car', skills: [], shift_start: '09:00', shift_end: '18:00',
  } as unknown as Engineer
  const scenario = { engineers: [engineer], orders: [] } as unknown as Scenario
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  await act(async () => root.render(<EngineerList
    scenario={scenario} plan={null} liveRoutes={null} selected={null} selectedOrder={null}
    onSelect={vi.fn()} onSelectOrder={vi.fn()} simStates={null} unavailable={new Set()}
    group={null} onGoToPlace={vi.fn()} filter={{ skills: [], transports: [] }} onFilter={vi.fn()} onHover={vi.fn()}
  />))
  expect(query).toHaveBeenCalledWith('rating.engineer', { day_id: 'day', engineer_id: 'engineer' })
  expect(host.querySelector('.eng-kind')?.textContent).toContain('4.75')
  act(() => root.unmount())
  host.remove()
})
