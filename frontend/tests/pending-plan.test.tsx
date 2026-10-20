// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { api } from '../src/api'
import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { DataContext, useKernelPlan, usePaths } from '../src/data/hooks'
import { forgetCompute, rememberCompute } from '../src/data/last-compute'
import { createDataStore } from '../src/data/store'
import type { ComputePreview, ComputeStatus } from '../src/data/useCompute'
import { EditorContext, type EditorContextValue } from '../src/shell/editor-context'
import { PendingPlan } from '../src/tree/PendingPlan'
import type { TreePlan } from '../src/tree/project-tree'
import { useVariantPreviews } from '../src/useVariantPreviews'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const view = fixture('kernel.plan')
const preview: ComputePreview = {
  variant_index: 1,
  name: 'Меньше инженеров',
  plan: { ...view.plan!, id: 'preview-first' },
  metrics: [
    { key: 'coverage-tiers.emergency', value: 2 },
    { key: 'kernel.placed', value: 12 },
    { key: 'kernel.engineers', value: 3 },
    { key: 'kernel.distance', value: 17000 },
  ],
  routes: view.routes,
  unassigned: view.unassigned,
  orders: view.orders,
  engineers: view.engineers,
}
const running: TreePlan = { id: 'run:kernel', name: 'Новый план', status: 'draft', baseline: false, running: true, summary: null, engine: null, kind: 'plan' }
let host: HTMLDivElement
let root: Root
let editor: EditorContextValue

function status(progress: number, previews: ComputePreview[] = []): ComputeStatus {
  return {
    state: 'running', progress, dayId: view.day.id, planId: null,
    message: { key: 'kernel.compute.progress', params: { remaining_s: 12 } },
    variants: { variant_index: previews.length + 1, variant_total: 3, variant_label: 'Меньший пробег', previews },
  }
}

beforeEach(() => {
  forgetCompute()
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  editor = {
    dayId: view.day.id, hoverPlan: null, setHoverPlan: vi.fn(), setWorkspace: vi.fn(),
    actions: { cancelRun: vi.fn() },
  } as unknown as EditorContextValue
})

afterEach(() => {
  act(() => root.unmount())
  host.remove()
  forgetCompute()
  vi.restoreAllMocks()
})

function draw(plans = [running]) {
  act(() => root.render(<EditorContext.Provider value={editor}><PendingPlan plans={plans} /></EditorContext.Provider>))
}

it('shows determinate progress and remaining seconds, announcing variant milestones without progress ticks', () => {
  act(() => rememberCompute(status(0.25)))
  draw()
  const live = host.querySelector('[aria-live="polite"]')!
  const milestone = live.textContent
  expect(milestone).toBe('Меньший пробег, 1 из 3')
  expect(host.querySelector('progress')?.value).toBe(0.25)
  expect(host.textContent).toContain('25 %')
  expect(host.textContent).toContain('~12 с')
  act(() => rememberCompute(status(0.3)))
  expect(live.textContent).toBe(milestone)
  expect(host.querySelector('progress')?.value).toBe(0.3)
  const cancel = host.querySelector<HTMLButtonElement>('[aria-label="Отменить расчёт"]')!
  expect(cancel.title).toBe('Отменить расчёт')
  expect(cancel.querySelector('svg')?.getAttribute('aria-hidden')).toBe('true')
  act(() => cancel.click())
  expect(editor.actions.cancelRun).toHaveBeenCalledOnce()
})

it('publishes completed variants with figures and opens their map from focus or click before replacing them on completion', () => {
  act(() => rememberCompute(status(0.6, [preview])))
  draw()
  const row = host.querySelector<HTMLButtonElement>('.tr-pending-preview')!
  expect(row.textContent).toContain('Меньше инженеров')
  expect(row.textContent).toContain('ав 2 · 12 · 3 инж · 17 км')
  expect(host.querySelector('[aria-live="polite"]')?.textContent).toContain('Готово вариантов: 1')
  act(() => row.focus())
  expect(editor.setHoverPlan).toHaveBeenCalledWith('preview-first')
  act(() => row.click())
  expect(editor.setWorkspace).toHaveBeenCalledWith('planning')
  act(() => rememberCompute({ state: 'done', progress: 1, message: null, planId: 'preview-first', dayId: view.day.id }))
  draw([])
  expect(host.querySelector('.tr-pending')).toBeNull()
})

it('hydrates the selected operation variant with its validator routes and published coordinates without fetching an uncommitted plan', () => {
  const getPlan = vi.spyOn(api, 'getPlan')
  const moved = {
    ...preview,
    plan: { ...preview.plan, routes: { ...preview.plan.routes, 'reserve-extra': ['new-operation-order'] } },
    routes: { ...preview.routes, 'reserve-extra': { ...Object.values(preview.routes)[0], engineer_id: 'reserve-extra' } },
    orders: [...preview.orders, { ...preview.orders[0], id: 'new-operation-order' }],
    engineers: [...preview.engineers, { ...preview.engineers[0], id: 'reserve-extra' }].map((engineer) => ({ ...engineer, start: { lat: 55.8, lon: 37.7, address: 'Старт варианта' } })),
  }
  act(() => rememberCompute(status(0.6, [moved])))
  let hook!: ReturnType<typeof useVariantPreviews>
  function Probe() {
    hook = useVariantPreviews(view.plan!.id, view)
    return null
  }
  act(() => root.render(<Probe />))
  act(() => hook.setHoverVariant('preview-first'))
  expect(hook.operationDisplay?.plan.id).toBe('preview-first')
  expect(hook.operationDisplay?.plan.metrics.assigned).toBe(12)
  expect(hook.operationDisplay?.plan.routes[0]?.stops.map((stop) => stop.order_id)).toEqual(Object.values(preview.plan.routes)[0])
  expect(hook.operationDisplay?.scenario.engineers[0].start.lat).toBe(55.8)
  expect(hook.operationDisplay?.scenario.engineers.some((engineer) => engineer.id === 'reserve-extra')).toBe(true)
  expect(hook.operationDisplay?.plan.routes.find((route) => route.engineer_id === 'reserve-extra')?.stops[0].order_id).toBe('new-operation-order')
  expect(hook.hoveredRoutes).toBeNull()
  expect(getPlan).not.toHaveBeenCalled()
  act(() => rememberCompute({ state: 'done', progress: 1, message: null, planId: 'preview-first', dayId: view.day.id }))
  expect(hook.operationDisplay).toBeNull()
  expect(getPlan).not.toHaveBeenCalled()
})

it('does not query stored plan or path endpoints for an uncommitted operation preview', () => {
  act(() => rememberCompute(status(0.6, [preview])))
  window.history.replaceState(null, '', `?day=${view.day.id}`)
  const transport = fixtureTransport()
  const query = vi.spyOn(transport, 'query')
  const store = createDataStore(transport)
  function Probe() {
    expect(useKernelPlan(view.day.id, preview.plan.id).data).toBeNull()
    expect(usePaths(preview.plan.id).data).toBeNull()
    return null
  }
  act(() => root.render(<DataContext.Provider value={store}><Probe /></DataContext.Provider>))
  expect(query).not.toHaveBeenCalled()
})
