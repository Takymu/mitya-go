// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import { DataContext } from './data/hooks'
import { kernelDisplay } from './data/kernel-display'
import { createDataStore } from './data/store'
import { KernelError } from './kernel/client'
import fixture from './kernel/fixtures/plan-view.json'
import type { Operation, PlanView } from './kernel/types'
import { useEventApply } from './useEventApply'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

afterEach(() => {
  vi.useRealTimers()
  document.body.innerHTML = ''
})

it('keeps following the same event operation after a transient polling failure', async () => {
  vi.useFakeTimers()
  const view = fixture as unknown as PlanView
  const operation = vi.fn()
    .mockRejectedValueOnce(new KernelError(503))
    .mockResolvedValueOnce({ id: 'event-op', state: 'done', result: JSON.stringify({ plan_id: view.plan!.id, result: { plans: [view.plan!.id] } }) })
  const transport = {
    query: async <T,>() => view as T,
    command: vi.fn(),
    startOperation: vi.fn(async () => ({ id: 'event-op', state: 'running' }) as Operation),
    operation,
    cancelOperation: vi.fn(),
  }
  const store = createDataStore(transport)
  const ask = vi.fn(async () => null)
  const close = vi.fn()
  const setError = vi.fn()
  let apply!: ReturnType<typeof useEventApply>
  function Probe() {
    apply = useEventApply({
      state: {} as never,
      previews: {} as never,
      requests: {} as never,
      eventReview: { ask, close } as never,
      setError,
      kernel: { dayId: view.day.id, view, display: kernelDisplay(view, null)!, onAccepted: vi.fn() },
    })
    return null
  }
  const root = createRoot(document.createElement('div'))
  await act(async () => root.render(<DataContext.Provider value={store}><Probe /></DataContext.Provider>))
  let outcome: unknown
  const result = apply({ type: 'engineer_unavailable', time: '13:00', engineer_id: 'E07' }).then(
    (value) => { outcome = value },
    (error) => { outcome = error },
  )
  await act(async () => vi.advanceTimersByTimeAsync(1000))
  await result

  expect(operation.mock.calls).toEqual([['event-op'], ['event-op']])
  expect(transport.startOperation).toHaveBeenCalledTimes(1)
  expect(ask).toHaveBeenCalledTimes(1)
  expect(setError).not.toHaveBeenCalled()
  expect(outcome).toMatchObject({ rejected: true })
  act(() => root.unmount())
})
