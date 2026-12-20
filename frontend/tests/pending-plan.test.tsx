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
import { ProjectTree } from '../src/tree/ProjectTree'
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
    variants: {
      variant_index: previews.length + 1, variant_total: 3, variant_label: 'Меньший пробег', previews,
      variants: ['Меньше инженеров', 'Меньший пробег', 'Ровная загрузка'].map((name, index) => ({
        index: index + 1, name, state: index < previews.length ? 'done' : index === previews.length ? 'running' : 'queued',
        progress: index === previews.length ? progress : 0, remaining_s: 12,
      })),
    },
  }
}

beforeEach(() => {
  forgetCompute()
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  editor = {
    dayId: view.day.id, hoverPlan: null, setHoverPlan: vi.fn(), setWorkspace: vi.fn(),
    actions: { cancelRun: vi.fn(), listSaved: vi.fn(async () => []) }, compute: { cancel: vi.fn() },
    live: { setPeekKey: vi.fn() }, days: [], variants: [], plan: null, job: null, mine: null,
    sim: { playing: false }, review: null, busy: true,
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
  expect(milestone).toBe('Меньше инженеров, Меньший пробег, Ровная загрузка')
  expect(host.querySelectorAll('.tr-pending-row')).toHaveLength(3)
  expect(host.textContent).toContain('В очереди')
  expect(host.querySelector('progress')?.value).toBe(0.25)
  expect(host.textContent).toContain('25 %')
  expect(host.textContent).toContain('~12 с')
  act(() => rememberCompute(status(0.3)))
  expect(live.textContent).toBe(milestone)
  expect(host.querySelector('progress')?.value).toBe(0.3)
  const cancel = host.querySelector<HTMLButtonElement>('[aria-label="Отменить расчёт «Меньше инженеров»"]')!
  expect(cancel.title).toBe('Отменить расчёт «Меньше инженеров»')
  expect(cancel.querySelector('svg')?.getAttribute('aria-hidden')).toBe('true')
  act(() => cancel.click())
  expect(editor.compute.cancel).toHaveBeenCalledWith(1)
  act(() => host.querySelector<HTMLButtonElement>('[aria-label="Отменить все расчёты"]')!.click())
  expect(editor.actions.cancelRun).toHaveBeenCalledOnce()
})

it('keeps the active row preview current when its first solution arrives after hover', () => {
  act(() => rememberCompute(status(0.1)))
  draw()
  act(() => host.querySelector<HTMLButtonElement>('.tr-pending-open')!.focus())
  expect(editor.setHoverPlan).toHaveBeenLastCalledWith(null)
  act(() => rememberCompute({ ...status(0.3), variants: { ...status(0.3).variants!, previews: [preview] } }))
  expect(editor.setHoverPlan).toHaveBeenLastCalledWith('preview-first')
})

it('moves completed rows into considered variants and previews active rows from focus', async () => {
  const activePreview = { ...preview, variant_index: 2, name: 'Меньший пробег', plan: { ...preview.plan, id: 'preview-active' } }
  act(() => rememberCompute({ ...status(0.6, [preview]), variants: { ...status(0.6, [preview]).variants!, previews: [preview, activePreview] } }))
  const tree = fixture('kernel.tree')
  tree.folders = tree.folders.map((folder) => ({ ...folder, days: folder.days.filter((day) => day.day.id === view.day.id) }))
  const store = createDataStore(fixtureTransport({ query: async (name, args) => name === 'kernel.tree' ? tree as never : fixtureTransport().query(name, args) }))
  await act(async () => root.render(<DataContext.Provider value={store}><EditorContext.Provider value={editor}><ProjectTree renaming={null} onRenamed={() => undefined} /></EditorContext.Provider></DataContext.Provider>))
  const groups = [...host.querySelectorAll('.tr-plan-group')]
  expect(groups[0].getAttribute('aria-label')).toBe('В работе')
  expect(groups[1].getAttribute('aria-label')).toBe('Принятый план')
  const considered = host.querySelector('[aria-label="Рассмотренные варианты"]')!
  const finished = [...considered.querySelectorAll<HTMLButtonElement>('.tr-plan-open')].find((row) => row.textContent?.includes('Меньше инженеров'))!
  expect(finished.textContent).toContain('ав 2 · 12 · 3 инж · 17 км')
  expect(finished.disabled).toBe(false)
  expect(host.querySelector('.tr-pending')?.textContent).not.toContain('Меньше инженеров')
  act(() => finished.focus())
  expect(editor.setHoverPlan).toHaveBeenLastCalledWith('preview-first')
  const active = host.querySelector<HTMLButtonElement>('.tr-pending-open')!
  await act(async () => active.focus())
  expect(editor.setHoverPlan).toHaveBeenLastCalledWith('preview-active')
  act(() => active.blur())
  expect(editor.setHoverPlan).toHaveBeenLastCalledWith(null)
  act(() => rememberCompute({ ...status(0.6, [preview]), state: 'cancelled' }))
  expect(host.querySelector('.tr-pending')).toBeNull()
  expect(host.querySelector('[aria-label="Рассмотренные варианты"]')?.textContent).toContain('Меньше инженеров')
  act(() => rememberCompute({ state: 'done', progress: 1, message: null, planId: 'preview-first', dayId: view.day.id }))
  expect(host.querySelector('[aria-label="Рассмотренные варианты"]')?.textContent).not.toContain('Меньше инженеров')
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
