// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'

import type { Plan } from '../types'
import { useJobCandidates } from './useJobCandidates'

const { query } = vi.hoisted(() => ({ query: vi.fn(async () => []) }))
vi.mock('../kernel/client', async (importOriginal) => ({ ...await importOriginal<typeof import('../kernel/client')>(), query }))
Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

it('loads candidates for schedule versions while ignoring geometry-only changes', async () => {
  const host = document.createElement('div')
  const root = createRoot(host)
  const onPreview = vi.fn()
  const plan = { id: 'plan-1', version: 1, routes: [{ engineer_id: 'e1', stops: [{ order_id: 'o1', travel_path: [] }] }] } as unknown as Plan

  function Consumer({ current, enabled }: { current: Plan; enabled: boolean }) {
    useJobCandidates({ plan: current, orderId: 'o1', enabled, locked: false, assignedEngineerId: 'e1', onPreview, onAssign: async () => ({ ok: true, text: '' }) })
    return null
  }

  await act(async () => root.render(<Consumer current={plan} enabled={false} />))
  expect(query).not.toHaveBeenCalled()

  await act(async () => root.render(<Consumer current={plan} enabled />))
  expect(query).toHaveBeenCalledTimes(1)

  const withGeometry = { ...plan, routes: [{ ...plan.routes[0], stops: [{ ...plan.routes[0].stops[0], travel_path: [[1, 2]] }] }] } as Plan
  await act(async () => root.render(<Consumer current={withGeometry} enabled />))
  expect(query).toHaveBeenCalledTimes(1)

  await act(async () => root.render(<Consumer current={{ ...withGeometry, version: 2 }} enabled />))
  expect(query).toHaveBeenCalledTimes(2)

  act(() => root.unmount())
})

it('sends one candidates query while the same order of the same plan is still loading', async () => {
  query.mockClear()
  const host = document.createElement('div')
  const root = createRoot(host)
  const onPreview = vi.fn()
  const plan = { id: 'plan-2', version: 1, routes: [{ engineer_id: 'e1', stops: [{ order_id: 'o1', travel_path: [] }] }] } as unknown as Plan

  function Consumer({ assigned }: { assigned: string }) {
    useJobCandidates({ plan, orderId: 'o1', enabled: true, locked: false, assignedEngineerId: assigned, onPreview, onAssign: async () => ({ ok: true, text: '' }) })
    return null
  }

  await act(async () => root.render(<><Consumer assigned="e1" /><Consumer assigned="e2" /></>))
  expect(query).toHaveBeenCalledTimes(1)

  act(() => root.unmount())
})
