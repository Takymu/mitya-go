// @vitest-environment jsdom
import { act, createElement } from 'react'
import { createRoot } from 'react-dom/client'
import { MapContainer, Polyline } from 'react-leaflet'
import { afterEach, expect, it, vi } from 'vitest'

import { api } from '../src/api'
import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { DataContext, useKernelPaths, usePaths } from '../src/data/hooks'
import { kernelDisplay } from '../src/data/kernel-display'
import { usePathBatches, type PathPriority } from '../src/data/path-batches'
import { createDataStore } from '../src/data/store'
import { straightPath } from '../src/geo'
import { RouteLoading } from '../src/map/RouteLoading'
import { routeShapeSegments } from '../src/map/trailPaths'
import { trailStyle } from '../src/map/trailStyle'
import type { PathsView } from '../src/kernel/types'
import { useRoadLegs } from '../src/useRoadLegs'
import { useRoads } from '../src/useRoads'
import type { Plan } from '../src/types'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

const mounted: ReturnType<typeof createRoot>[] = []
afterEach(() => {
  mounted.splice(0).forEach((root) => act(() => root.unmount()))
  vi.restoreAllMocks()
  document.body.replaceChildren()
  window.history.replaceState(null, '', '/')
})

function mount() {
  const container = document.createElement('div')
  document.body.append(container)
  const root = createRoot(container)
  mounted.push(root)
  return { container, root }
}

it('shares bounded kernel prefetch, draws no pending leg and advances determinate progress after each batch', async () => {
  window.history.replaceState(null, '', '/?day=demo&plan=p-0102')
  const view = fixture('kernel.plan')
  const shapes = fixture('kernel.paths')
  shapes.estimated.E07 = [false, false, true, false]
  const pending: { ids: string[]; resolve: (paths: PathsView) => void; reject: () => void }[] = []
  const query = vi.fn(async (name: string, args: Record<string, unknown>) => {
    if (name === 'kernel.plan') {
      return view
    }
    return new Promise<PathsView>((resolve, reject) => pending.push({ ids: args.engineer_ids as string[], resolve, reject: () => reject(new Error('offline')) }))
  })
  const store = createDataStore(fixtureTransport({ query: query as ReturnType<typeof fixtureTransport>['query'] }))
  const { root, container } = mount()
  function Probe() {
    const paths = useKernelPaths('demo', 'p-0102')
    const display = kernelDisplay(view, paths.data)!
    const ids = view.plan!.routes.E07
    const orders = Object.fromEntries(display.scenario.orders.map((order) => [order.id, order]))
    const segments = routeShapeSegments('E07', ids, straightPath('E07', ids, display.scenario, orders), display.geometry)
    const completed = Object.values(paths.data?.legs ?? {}).reduce((sum, legs) => sum + legs.length, 0)
    return createElement('div', null,
      createElement(RouteLoading, { completed, total: 10 }),
      createElement(MapContainer, { center: [55.75, 37.62], zoom: 10 }, segments.map((segment, index) => createElement(Polyline, {
        key: index,
        positions: segment.path,
        pathOptions: { dashArray: trailStyle({ transport: 'car', travelled: false, estimated: segment.estimated }).dashArray },
      }))))
  }
  function SecondConsumer() {
    usePaths('p-0102')
    return null
  }
  await act(async () => { root.render(createElement(DataContext.Provider, { value: store }, createElement(Probe), createElement(SecondConsumer))) })
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)) })

  expect(pending).toHaveLength(2)
  expect(pending[0].ids).toEqual(['E07', 'E10'])
  expect(query.mock.calls.filter(([name]) => name === 'kernel.plan')).toHaveLength(1)
  expect(container.querySelector('progress')?.value).toBe(0)
  expect(container.textContent).toContain('Загрузка маршрутов: 0 из 10')
  expect(container.querySelector('.leaflet-overlay-pane path')).toBeNull()

  await act(async () => { pending[0].resolve({ ...shapes,
    legs: Object.fromEntries(pending[0].ids.map((id) => [id, shapes.legs[id]])),
    estimated: Object.fromEntries(pending[0].ids.map((id) => [id, shapes.estimated[id]])),
  }) })

  expect(pending).toHaveLength(2)
  expect(pending[1].ids).toEqual(['E02'])
  expect(container.querySelector('progress')?.value).toBe(7)
  expect(container.querySelector('progress')?.max).toBe(10)
  expect(container.textContent).toContain('Загрузка маршрутов: 7 из 10')
  expect(container.querySelectorAll('.leaflet-overlay-pane path')).toHaveLength(4)
  expect(container.querySelectorAll('.leaflet-overlay-pane path')[0].getAttribute('stroke-dasharray')).toBeNull()
  expect(container.querySelectorAll('.leaflet-overlay-pane path')[2].getAttribute('stroke-dasharray')).toBe('3 5')

  await act(async () => { pending[1].reject() })
  expect(container.querySelector('progress')).toBeNull()
  expect(query.mock.calls.filter(([name]) => name === 'kernel.paths')).toHaveLength(2)
})

it('hides completed route progress and keeps the requested count in its accessible label', async () => {
  const { root, container } = mount()
  await act(async () => { root.render(createElement(RouteLoading, { completed: 34, total: 120 })) })
  expect(container.querySelector('[role="status"]')?.textContent).toBe('Загрузка маршрутов: 34 из 120')
  expect(container.querySelector('progress')?.getAttribute('aria-label')).toBe('Загрузка маршрутов: 34 из 120')
  expect(container.querySelector('progress')?.value).toBe(34)
  expect(container.querySelector('progress')?.max).toBe(120)
  await act(async () => { root.render(createElement(RouteLoading, { completed: 120, total: 120 })) })
  expect(container.textContent).toBe('')
})

it('estimates remaining seconds from the observed completion rate and resets after progress restarts', async () => {
  const now = vi.spyOn(Date, 'now').mockReturnValue(1000)
  const { root, container } = mount()
  await act(async () => { root.render(createElement(RouteLoading, { completed: 0, total: 65 })) })
  expect(container.textContent).toBe('Загрузка маршрутов: 0 из 65')
  now.mockReturnValue(10000)
  await act(async () => { root.render(createElement(RouteLoading, { completed: 12, total: 65 })) })
  expect(container.textContent).toBe('Загрузка маршрутов: 12 из 65 · ~40 с')
  expect(container.querySelector('progress')?.getAttribute('aria-label')).toBe(container.textContent)
  now.mockReturnValue(20000)
  await act(async () => { root.render(createElement(RouteLoading, { completed: 0, total: 65 })) })
  expect(container.textContent).toBe('Загрузка маршрутов: 0 из 65')
  now.mockReturnValue(21000)
  await act(async () => { root.render(createElement(RouteLoading, { completed: 13, total: 65 })) })
  expect(container.textContent).toBe('Загрузка маршрутов: 13 из 65 · ~4 с')
})

it('prioritizes the current viewport, shares two concurrent batches and publishes out-of-order results', async () => {
  const view = fixture('kernel.plan')
  const order = view.orders[0]
  view.engineers = Array.from({ length: 7 }, (_, index) => ({ ...view.engineers[0], id: `engineer-${index}`, start: { lat: index, lon: 0 } }))
  view.plan!.routes = Object.fromEntries(view.engineers.map((engineer) => [engineer.id, [order.id]]))
  const pending: { ids: string[]; resolve: (paths: PathsView) => void }[] = []
  const query = vi.fn((_name: string, args: Record<string, unknown>) => new Promise<PathsView>((resolve) => pending.push({ ids: args.engineer_ids as string[], resolve })))
  const store = createDataStore(fixtureTransport({ query: query as ReturnType<typeof fixtureTransport>['query'] }))
  const { root, container } = mount()
  let visible = 6
  const priority: PathPriority = (points) => points[0]?.[0] === visible
  function Probe({ priority }: { priority?: PathPriority }) {
    const paths = usePathBatches(store, 'demo', { state: 'ready', data: view, error: null }, priority)
    return createElement('output', null, JSON.stringify({ state: paths.state, ids: Object.keys(paths.data?.legs ?? {}) }))
  }
  const answer = (index: number, plan = view.plan) => ({
    plan,
    legs: Object.fromEntries(pending[index].ids.map((id) => [id, [[[0, 0], [1, 1]]]])),
    estimated: Object.fromEntries(pending[index].ids.map((id) => [id, [false]])),
    detours: {},
  }) as PathsView
  await act(async () => { root.render(createElement('div', null, createElement(Probe), createElement(Probe, { priority }))) })
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)) })
  expect(pending.map((batch) => batch.ids)).toEqual([['engineer-6'], ['engineer-0', 'engineer-1']])
  visible = 5
  await act(async () => { pending[1].resolve(answer(1)) })
  expect(pending[2].ids).toEqual(['engineer-5'])
  expect(JSON.parse(container.querySelector('output')!.textContent!)).toEqual({ state: 'loading', ids: ['engineer-0', 'engineer-1'] })
  await act(async () => { pending[0].resolve(answer(0)) })
  expect(pending[3].ids).toEqual(['engineer-2', 'engineer-3'])
  await act(async () => { pending[2].resolve(answer(2)) })
  expect(pending[4].ids).toEqual(['engineer-4'])
  await act(async () => { pending[4].resolve(answer(4)) })
  expect(JSON.parse(container.querySelector('output')!.textContent!).state).toBe('loading')
  await act(async () => { pending[3].resolve(answer(3)) })
  expect(JSON.parse(container.querySelector('output')!.textContent!)).toEqual({ state: 'ready', ids: ['engineer-0', 'engineer-1', 'engineer-6', 'engineer-5', 'engineer-4', 'engineer-2', 'engineer-3'] })
  expect(query).toHaveBeenCalledTimes(5)
})

it('ignores paths from a stale plan version and does not carry them into the next plan session', async () => {
  const view = fixture('kernel.plan')
  view.plan!.routes = { E07: view.plan!.routes.E07 }
  const pending: { resolve: (paths: PathsView) => void }[] = []
  const query = vi.fn(() => new Promise<PathsView>((resolve) => pending.push({ resolve })))
  const store = createDataStore(fixtureTransport({ query: query as ReturnType<typeof fixtureTransport>['query'] }))
  const { root, container } = mount()
  const shapes = fixture('kernel.paths')
  shapes.estimated.E07 = shapes.estimated.E07.map(() => false)
  function Probe() {
    const paths = usePathBatches(store, 'demo', { state: 'ready', data: view, error: null })
    return createElement('output', null, JSON.stringify(paths.data))
  }
  await act(async () => { root.render(createElement(Probe)) })
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)) })
  await act(async () => { pending[0].resolve({ ...shapes, plan: { ...view.plan!, version: view.plan!.version + 1 } }) })
  expect(JSON.parse(container.textContent!).estimated.E07.every(Boolean)).toBe(true)
  expect(JSON.parse(container.textContent!).legs.E07).not.toEqual(shapes.legs.E07)
  view.plan = { ...view.plan!, id: 'next-plan', version: 1 }
  await act(async () => { root.render(createElement(Probe)) })
  expect(JSON.parse(container.textContent!).legs).toEqual({})
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)) })
  await act(async () => { pending[1].resolve({ ...shapes, plan: view.plan }) })
  expect(JSON.parse(container.textContent!).plan.id).toBe('next-plan')
  expect(JSON.parse(container.textContent!).estimated.E07.some(Boolean)).toBe(false)
})

it('leaves live legs absent while loading and marks only failed legs estimated across batches', async () => {
  const pending: { routes: Record<string, string[]>; resolve: (answer: Awaited<ReturnType<typeof api.geometryLegs>>) => void; reject: () => void }[] = []
  vi.spyOn(api, 'geometryLegs').mockImplementation((args) => new Promise((resolve, reject) => pending.push({ routes: args.routes, resolve, reject: () => reject(new Error('offline')) })))
  const routes = { car: ['A', 'B'], bike: ['A', 'B'], foot: ['A', 'B'] }
  const scope = { planId: 'p' }
  const straight: [number, number][] = [[1, 1], [2, 2], [3, 3]]
  const { root, container } = mount()
  function Probe() {
    const lookup = useRoadLegs(scope, routes)
    return createElement('span', null, JSON.stringify(Object.keys(routes).map((id) => routeShapeSegments(id, routes[id as keyof typeof routes], straight, null, lookup))))
  }
  await act(async () => {
    root.render(createElement(Probe))
    await new Promise((resolve) => setTimeout(resolve, 10))
  })
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, 10)) })
  expect(pending).toHaveLength(1)
  expect(Object.keys(pending[0].routes)).toEqual(['car', 'bike'])
  expect(container.textContent).toBe('[[],[],[]]')
  await act(async () => { pending[0].resolve({ available: true, legs: { car: [straight.slice(0, 2), null], bike: [null, null] } }) })
  expect(pending).toHaveLength(2)
  expect(Object.keys(pending[1].routes)).toEqual(['foot'])
  expect(JSON.parse(container.textContent!)[0].map((leg: { estimated: boolean }) => leg.estimated)).toEqual([false, true])
  expect(JSON.parse(container.textContent!)[2]).toEqual([])
  await act(async () => { pending[1].reject() })
  expect(JSON.parse(container.textContent!)[2].every((leg: { estimated: boolean }) => leg.estimated)).toBe(true)
})

it('loads legacy plan geometry progressively without exposing pending engineer lines', async () => {
  const pending: { ids: string[]; resolve: (answer: Awaited<ReturnType<typeof api.geometry>>) => void; reject: () => void }[] = []
  vi.spyOn(api, 'geometry').mockImplementation((_planId, ids) => new Promise((resolve, reject) => pending.push({ ids: ids!, resolve, reject: () => reject(new Error('offline')) })))
  const plan = { id: 'legacy', routes: ['car', 'bike', 'foot'].map((id) => ({ engineer_id: id, stops: [{ order_id: 'A' }] })) } as Plan
  const variants = {}
  const { root, container } = mount()
  function Probe() {
    const { roadsFor } = useRoads(plan, variants)
    const geometry = roadsFor(plan)
    return createElement('span', null, JSON.stringify({ loading: geometry?.loading, legs: plan.routes.map((route) => routeShapeSegments(route.engineer_id, ['A'], [[1, 1], [2, 2]], geometry)) }))
  }
  await act(async () => { root.render(createElement(Probe)) })
  expect(pending[0].ids).toEqual(['car', 'bike'])
  expect(JSON.parse(container.textContent!).legs).toEqual([[], [], []])
  await act(async () => { pending[0].resolve({ available: true, source: 'osrm', profile: 'car', errors: [], routes: {}, legs: { car: [[[1, 1], [1, 2], [2, 2]]], bike: [[[1, 1], [2, 1], [2, 2]]] } }) })
  expect(pending[1].ids).toEqual(['foot'])
  expect(JSON.parse(container.textContent!).loading).toBe(true)
  expect(JSON.parse(container.textContent!).legs[2]).toEqual([])
  await act(async () => { pending[1].reject() })
  expect(JSON.parse(container.textContent!).loading).toBe(false)
  expect(JSON.parse(container.textContent!).legs[2]).toEqual([{ path: [[1, 1], [2, 2]], estimated: true }])
})
