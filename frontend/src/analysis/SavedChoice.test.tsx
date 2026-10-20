// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'

import { DataContext } from '../data/hooks'
import type { DataStore } from '../data/store'
import type { Matched } from '../types'
import { useComparedPlans } from '../useComparedPlans'

const { previewSaved, getPlan, matchedFrom } = vi.hoisted(() => ({
  previewSaved: vi.fn(async () => ({})),
  getPlan: vi.fn(async () => ({})),
  matchedFrom: vi.fn(() => ({ optimized: { id: 'snapshot' } })),
}))

vi.mock('../api', () => ({ api: { previewSaved, getPlan } }))
vi.mock('../derive', () => ({ matchedFrom }))

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

it('loads a saved choice through read-only preview without activating or requesting a plan ID', async () => {
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  const store = { subscribeRevision: () => () => undefined, revision: () => 0 } as unknown as DataStore
  let choices: Record<string, Matched> = {}

  function Consumer() {
    choices = useComparedPlans({ tab: 'compare', targetId: 'saved:s12345678', dayId: 'demo', kernelDay: false, plan: null, onError: vi.fn() }).byId
    return null
  }

  await act(async () => {
    root.render(<DataContext.Provider value={store}><Consumer /></DataContext.Provider>)
  })

  expect(previewSaved).toHaveBeenCalledOnce()
  expect(previewSaved).toHaveBeenCalledWith('s12345678')
  expect(getPlan).not.toHaveBeenCalled()
  expect(matchedFrom).toHaveBeenCalledOnce()
  expect(choices['saved:s12345678']?.optimized.id).toBe('snapshot')

  act(() => root.unmount())
  host.remove()
})
