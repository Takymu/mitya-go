// @vitest-environment jsdom
import { act, useState } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { api } from '../src/api'
import { DEFAULT_PARAMS } from '../src/components/PlanControl'
import { fixture } from '../src/data/fixture-transport'
import { kernelDisplay } from '../src/data/kernel-display'
import { selectionOf, useEditorUrl } from '../src/shell/useEditorUrl'
import type { PlanResponse } from '../src/types'
import { usePlanLoading } from '../src/usePlanLoading'
import { usePlanState } from '../src/usePlanState'

const DAYS = [{ id: 'demo' }, { id: 'vostok' }]
const noop = vi.fn()
const dependencies = {
  enabled: true,
  required: new Set<string>(),
  map: { clearMap: noop },
  previews: { setVariantPlans: noop, setHoverVariant: noop },
  requests: { cancelPlan: noop },
  live: {},
  compared: { clear: noop },
  resetRoads: noop,
  setError: noop,
} as unknown as Parameters<typeof usePlanLoading>[0]

let root: Root | null = null
let host: HTMLElement | null = null

function deferred<T>() {
  let resolve!: (value: T) => void
  const promise = new Promise<T>((done) => { resolve = done })
  return { promise, resolve }
}

function response(id: string): PlanResponse {
  const { plan, scenario } = kernelDisplay(fixture('kernel.plan'), null)!
  return { optimized: { ...plan, id }, baseline: plan, scenario, variants: [], comparison: [], control: null, diff: null } as unknown as PlanResponse
}

function Editor({ ready }: { ready: boolean }) {
  const state = usePlanState()
  const [dayId, setDay] = useState('demo')
  const [urlRestored, setUrlRestored] = useState(false)
  const [params, setParams] = useState(DEFAULT_PARAMS)
  const [order, focusOrder] = useState<string | null>(null)
  const [at, setAt] = useState<number | null>(null)
  const loading = usePlanLoading({
    ...dependencies,
    state,
    restoreCurrent: urlRestored,
    catalog: { scenarioId: dayId, scenarioVersion: 0 } as Parameters<typeof usePlanLoading>[0]['catalog'],
    params,
    setParams,
  })
  useEditorUrl({
    days: DAYS,
    daysReady: ready,
    dayId,
    setDay,
    planId: state.plan?.id ?? null,
    selection: selectionOf(order, null),
    at,
    openPlan: async (id) => loading.accept(await api.getPlan(id)),
    focusOrder,
    selectEngineer: noop,
    setAt,
    onRestored: () => setUrlRestored(true),
  })
  return <output>{state.plan?.id ?? 'none'}</output>
}

async function render(ready: boolean) {
  if (root === null) {
    host = document.createElement('div')
    document.body.append(host)
    root = createRoot(host)
  }
  await act(async () => root!.render(<Editor ready={ready} />))
}

beforeEach(() => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  window.history.replaceState(null, '', '/?day=demo&plan=p0007&orders=V-046&at=847')
  vi.spyOn(api, 'scenario').mockResolvedValue(response('p0007').scenario)
})

afterEach(async () => {
  await act(async () => root?.unmount())
  host?.remove()
  root = null
  host = null
  vi.restoreAllMocks()
})

describe('editor startup plan restoration', () => {
  it('waits for a slow explicit plan while a different current plan is available', async () => {
    const requested = deferred<PlanResponse>()
    const current = deferred<PlanResponse | null>()
    vi.spyOn(api, 'getPlan').mockReturnValue(requested.promise)
    vi.spyOn(api, 'currentPlan').mockReturnValue(current.promise)
    await render(false)

    expect(api.getPlan).not.toHaveBeenCalled()
    expect(api.currentPlan).not.toHaveBeenCalled()
    await render(true)
    expect(api.getPlan).toHaveBeenCalledWith('p0007')

    await act(async () => current.resolve(response('p0025')))
    expect(host?.textContent).toBe('none')
    expect(window.location.search).toBe('?day=demo&plan=p0007&orders=V-046&at=847')

    await act(async () => requested.resolve(response('p0007')))
    expect(host?.textContent).toBe('p0007')
    expect(api.currentPlan).toHaveBeenCalledOnce()
    expect(window.location.search).toBe('?day=demo&plan=p0007&orders=V-046&at=847')
  })

  it('loads the current plan automatically when the link has no plan', async () => {
    window.history.replaceState(null, '', '/?day=demo&orders=V-046&at=847')
    vi.spyOn(api, 'getPlan')
    vi.spyOn(api, 'currentPlan').mockResolvedValue(response('p0025'))
    await render(true)

    expect(api.getPlan).not.toHaveBeenCalled()
    expect(api.currentPlan).toHaveBeenCalledWith('demo')
    expect(host?.textContent).toBe('p0025')
    expect(window.location.search).toBe('?day=demo&plan=p0025&orders=V-046&at=847')
  })
})
