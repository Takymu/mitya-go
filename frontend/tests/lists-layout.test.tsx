// @vitest-environment jsdom
import { act, useCallback, useState, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { renderToString } from 'react-dom/server'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { readFileSync } from 'node:fs'

const listsCss = readFileSync('src/lists/lists.css', 'utf8')
const engineerListCss = readFileSync('src/lists/EngineerList.css', 'utf8')
const tokensCss = readFileSync('src/theme/tokens.css', 'utf8')

import { kernelOf } from '../src/kernel/useKernel'
import type { AssignResult } from '../src/components/useJobCandidates'
import type { PluginStatus } from '../src/kernel/types'
import { inspectedItem } from '../src/inspector/inspector-tabs'
import { setDayMode } from '../src/day/day-mode'
import { api } from '../src/api'
import { runCommand } from '../src/commands/registry'
import { ListsPanel } from '../src/lists/ListsPanel'
import { EngineerRoute } from '../src/lists/EngineerList'
import { listTabs, nextTab } from '../src/lists/lists-view'
import { OrdersTable, visibleOrders } from '../src/lists/OrdersTable'
import { EditorContext, type EditorContextValue, type Workspace } from '../src/shell/editor-context'
import { editorUrl, selectionOf } from '../src/shell/useEditorUrl'
import { clampSize, defaultPanel, PANEL_LIMITS, readPanel, writePanel } from '../src/shell/usePanelLayout'
import { SlotContextProvider } from '../src/slots/Slot'
import type { FrontendPlugin, SlotProps } from '../src/slots/types'
import { readUrlState, writeUrlState } from '../src/state/url-state'
import type { EventKind, Plan, Scenario } from '../src/types'
import { NO_FILTER } from '../src/engineer-filter'
import fieldPlugins from './fixtures/kernel/field-events-plugins.json'

const EMPTY = { day: null, plan: null, selection: { orders: [], engineers: [] }, at: null, page: null }

function memoryStore() {
  const items = new Map<string, string>()
  return {
    getItem: (key: string) => items.get(key) ?? null,
    setItem: (key: string, value: string) => {
      items.set(key, value)
    },
    items,
  }
}

const scenario = {
  id: 'demo',
  name: 'Демо',
  date: '2026-08-17',
  office: { address: 'Офис', lat: 55.7, lon: 37.6 },
  orders: [
    {
      id: 'V-001',
      external_id: '74198',
      address: 'г. Москва, улица 1, дом 2',
      address_normalized: 'улица 1, дом 2',
      district: 'Центр',
      lat: 55.71,
      lon: 37.61,
      geocode_quality: 'exact',
      skill: 'local',
      work_type: 'Подключение',
      description: '',
      duration_min: 60,
      window_start: '10:00',
      window_end: '12:00',
      priority: 'normal',
      priority_tier: 2,
      required_transport: null,
      attributes: {},
    },
    {
      id: 'V-002',
      external_id: '',
      address: 'г. Москва, улица 3, дом 4',
      address_normalized: 'улица 3, дом 4',
      district: 'Центр',
      lat: 55.72,
      lon: 37.62,
      geocode_quality: 'exact',
      skill: 'connection',
      work_type: 'Дозаказ',
      description: '',
      duration_min: 45,
      window_start: '14:00',
      window_end: '16:00',
      priority: 'urgent',
      priority_tier: 1,
      required_transport: null,
      attributes: {},
    },
  ],
  engineers: [
    {
      id: 'E1',
      name: 'Инженер 1',
      skills: ['local'],
      transport: 'car',
      shift_start: '09:00',
      shift_end: '18:00',
      start: { address: 'Офис', lat: 55.7, lon: 37.6 },
    },
  ],
  events: [],
  meta: { source: 'test', generator_seed: null, geocoder: 'test', notes: '' },
} as unknown as Scenario

const plan = {
  id: 'p1',
  routes: [
    {
      engineer_id: 'E1',
      distance_km: 4,
      travel_min: 20,
      stops: [
        {
          order_id: 'V-001',
          seq: 1,
          travel_km: 4,
          travel_min: 20,
          arrival: '09:40',
          wait_min: 20,
          start: '10:00',
          finish: '11:00',
          locked: false,
          late_min: 0,
          departure: '09:20',
        },
      ],
    },
  ],
  unassigned: [],
  metrics: { late_risk: null },
} as unknown as Plan

const SLOT_PROPS: SlotProps = { dayId: 'demo', planId: 'p1', planVersion: 1, selection: { orders: [], engineers: [] }, at: null, workspace: 'planning' }
const pluginStatus = { enabled: true, manifest: { id: 'stress', frontend: true } } as unknown as PluginStatus
const stressPlugin: FrontendPlugin = { id: 'stress', panels: [{ id: 'load', title: 'Нагрузка', Component: () => <p>нагрузка</p> }] }

function Editor({ workspace, startOpen, plugins = [], real = false, startInspectorOpen = true, emergencyForm = false, assign = async () => ({ ok: true, text: '' }) }: { workspace: Workspace; startOpen: boolean; plugins?: FrontendPlugin[]; real?: boolean; startInspectorOpen?: boolean; emergencyForm?: boolean; assign?: () => Promise<AssignResult> }) {
  const [queueFilter, setQueueFilter] = useState<'all' | 'unplaced' | 'urgent' | 'required'>('all')
  const [selectedOrder, setSelectedOrder] = useState<string | null>(null)
  const [open, setOpen] = useState(startOpen)
  const [sizes, setSizes] = useState<Record<string, number>>({})
  const resize = useCallback((_panel: string, size: number) => setSizes((previous) => ({ ...previous, [workspace]: size })), [workspace])
  const [inspectorOpen, setInspectorOpen] = useState(startInspectorOpen)
  const [form, setForm] = useState<EventKind | null>(emergencyForm ? 'urgent_order' : null)
  const sim = { events: [], clock: 600, clockLabel: '10:00', busy: false, add: () => undefined }
  const simView = { form, setForm, picked: emergencyForm ? [55.7, 37.6] : null, setPicked: () => undefined, states: [], statusFilter: null, setStatusFilter: () => undefined, byId: {}, group: null, unavailable: new Set() }
  const editor = {
    workspace,
    plan,
    view: { workspaceScenario: scenario, workspacePlan: plan, displayPlan: plan, simMode: emergencyForm, simView, nowLabel: '' },
    live: { liveRoutes: null },
    sim,
    hoverPlan: null,
    review: null,
    map: {
      queueFilter,
      setQueueFilter,
      selectedOrder,
      selectOrder: setSelectedOrder,
      selectedEngineer: null,
      selectEngineer: () => undefined,
      focusOrder: () => undefined,
      focusPlace: () => undefined,
      engineerFilter: NO_FILTER,
      setEngineerFilter: () => undefined,
      setHoverEngineer: () => undefined,
    },
    changes: { changed: new Set(), unavailable: new Set(), scheduleChanged: new Set() },
    cursor: null,
    now: null,
    actions: { togglePinned: () => undefined, changeSettings: () => undefined, assign },
    required: new Set(),
    selection: selectionOf(selectedOrder, null),
    kernel: kernelOf({ state: 'on', plugins: real ? fieldPlugins as never : plugins.length > 0 ? [pluginStatus] : [] } as never),
    kernelDay: real,
    panels: {
      bottom: { open, size: sizes[workspace] ?? 300 },
      right: { open: inspectorOpen, size: 360 },
      toggle: (panel: string) => panel === 'right' ? setInspectorOpen((value) => !value) : setOpen((value) => !value),
      resize,
    },
  } as unknown as EditorContextValue

  return (
    <SlotContextProvider value={SLOT_PROPS} kernel={editor.kernel} plugins={plugins}>
      <EditorContext.Provider value={editor}>
        <div className="sh-center">
          <div className="sh-view" />
          <ListsPanel />
          <output data-inspector-open={inspectorOpen} data-panel-height={sizes[workspace] ?? 300}>{editor.selection.orders.join(',')}</output>
        </div>
      </EditorContext.Provider>
    </SlotContextProvider>
  )
}

let root: Root | null = null
let host: HTMLElement | null = null

function mount(element: ReactNode): HTMLElement {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  act(() => root!.render(element))
  return host
}

afterEach(() => {
  act(() => setDayMode('simulation'))
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
  vi.unstubAllGlobals()
})

const tabNames = (box: HTMLElement) => [...box.querySelectorAll('.ls-tabs [role=tab]')].map((tab) => tab.firstChild?.textContent)

it('reveals, scrolls to and focuses an order requested by the map menu', () => {
  let frame: FrameRequestCallback | undefined
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => { frame = callback; return 1 })
  const box = mount(<Editor workspace="planning" startOpen={false} />)
  act(() => { expect(runCommand('shell.lists.order', 'V-002')).toBe(true) })
  const row = box.querySelector<HTMLElement>('.ls-section.orders .ls-row[aria-current="true"]')!
  expect(row.textContent).toContain('V-002')
  const scroll = vi.fn()
  row.scrollIntoView = scroll
  const focus = vi.spyOn(row, 'focus')
  act(() => frame?.(0))
  expect(scroll).toHaveBeenCalledWith({ block: 'nearest' })
  expect(focus).toHaveBeenCalledWith({ preventScroll: true })
  expect(document.activeElement).toBe(row)
})

const tab = (box: HTMLElement, name: string) => [...box.querySelectorAll<HTMLButtonElement>('.ls-tabs [role=tab]')].find((item) => item.firstChild?.textContent === name)!

function press(target: Element, key: string) {
  act(() => {
    target.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }))
  })
}

function dragStart(target: Element) {
  const event = new Event('dragstart', { bubbles: true, cancelable: true })
  Object.defineProperty(event, 'dataTransfer', { value: { setData: () => undefined, effectAllowed: '' } })
  act(() => {
    target.dispatchEvent(event)
  })
}

function dragEnd(target: Element) {
  act(() => {
    target.dispatchEvent(new Event('dragend', { bubbles: true }))
  })
}

describe('lists layout', () => {
  it('keeps engineer route stop buttons at least 24 pixels tall', () => {
    const style = document.createElement('style')
    style.textContent = engineerListCss
    document.head.append(style)
    try {
      const box = mount(
        <EngineerRoute
          route={plan.routes[0]}
          color="black"
          orders={Object.fromEntries(scenario.orders.map((order) => [order.id, order]))}
          selectedOrder={null}
          onSelectOrder={() => undefined}
        />,
      )
      const stops = [...box.querySelectorAll<HTMLButtonElement>('button.stop')]
      expect(stops).toHaveLength(plan.routes[0].stops.length)
      expect(stops.length).toBeGreaterThan(0)
      for (const stop of stops) {
        expect(getComputedStyle(stop).minHeight).toBe('var(--row-l)')
      }
      expect(tokensCss.match(/--row-l:\s*(\d+px)/)?.[1]).toBe('24px')
    } finally {
      style.remove()
    }
  })

  it('opens the lists by default on tall screens and keeps them collapsed on low ones', () => {
    for (const width of [1920, 1366, 1280]) {
      expect(defaultPanel('bottom', 'planning', width, 1080).open).toBe(true)
      expect(defaultPanel('bottom', 'day', width, 900).open).toBe(true)
      expect(defaultPanel('bottom', 'planning', width, 640).open).toBe(false)
      expect(defaultPanel('bottom', 'day', width, 700).open).toBe(false)
      expect(defaultPanel('bottom', 'analysis', width, 1080).open).toBe(false)
    }
    expect(defaultPanel('bottom', 'planning', 1920).size).toBe(PANEL_LIMITS.bottom.initial)
    expect(defaultPanel('bottom', 'planning', 1366).size).toBe(PANEL_LIMITS.bottom.initial)
    expect(defaultPanel('bottom', 'planning', 1280).size).toBeLessThan(PANEL_LIMITS.bottom.initial)
  })

  it('keeps one lists state for all workspaces across a reload', () => {
    const store = memoryStore()
    writePanel(store, 'bottom', 'planning', { open: true, size: 280 })
    writePanel(store, 'bottom', 'day', { open: true, size: 420 })

    expect(readPanel(store, 'bottom', 'planning', 1920)).toEqual({ open: true, size: 420 })
    expect(readPanel(store, 'bottom', 'analysis', 1920)).toEqual({ open: true, size: 420 })
    expect([...store.items.keys()].sort()).toEqual(['layout:bottom'])
  })

  it('clamps the lists height to the panel limits', () => {
    expect(clampSize('bottom', 10)).toBe(PANEL_LIMITS.bottom.min)
    expect(clampSize('bottom', 10_000)).toBe(PANEL_LIMITS.bottom.max)
  })

  it('lets the lists grow to the full height of a large screen', () => {
    expect(clampSize('bottom', 1300)).toBe(1300)
  })
})

describe('lists tabs', () => {
  it('shows the schedule in planning and day, events only in day and plugin panels after them', () => {
    expect(listTabs('planning', false, ['stress.load'])).toEqual(['orders', 'engineers', 'schedule', 'stress.load'])
    expect(listTabs('day', false)).toEqual(['orders', 'engineers', 'schedule', 'events'])
    expect(listTabs('day', false, [], true)).toEqual(['orders', 'engineers', 'schedule', 'events', 'field'])
    expect(listTabs('planning', false, [], true)).toEqual(['orders', 'engineers', 'schedule'])
    expect(listTabs('analysis', false, ['stress.load'])).toEqual(['orders', 'engineers'])
  })

  it('keeps the same tabs at every panel width', () => {
    for (const workspace of ['planning', 'day', 'analysis']) {
      expect(listTabs(workspace, true, ['stress.load'], true)).toEqual(listTabs(workspace, false, ['stress.load'], true))
    }
  })

  it.each([1000, 1700])('keeps orders selectable with the inspector closed at panel width %i', (width) => {
    vi.stubGlobal('ResizeObserver', class {
      constructor(private callback: ResizeObserverCallback) {}
      observe(element: HTMLElement) {
        Object.defineProperty(element, 'clientWidth', { value: width })
        this.callback([], this as unknown as ResizeObserver)
      }
      disconnect() {}
    })
    const box = mount(<Editor workspace="planning" startOpen startInspectorOpen={false} />)
    expect(tabNames(box)).toEqual(['Заявки', 'Инженеры', 'Расписание'])
    expect(box.querySelector('output')?.dataset.inspectorOpen).toBe('false')
    expect(box.querySelectorAll('.ls-orders')).toHaveLength(1)

    act(() => box.querySelector<HTMLElement>('tr[aria-label="Выбрать заявку V-002"]')!.click())

    expect(box.querySelector('output')?.textContent).toBe('V-002')
    expect(box.querySelector('output')?.dataset.inspectorOpen).toBe('true')
    expect(box.querySelector('tr[aria-current="true"]')?.getAttribute('aria-label')).toBe('Выбрать заявку V-002')
    act(() => tab(box, 'Инженеры').click())
    expect(box.querySelectorAll('.ls-orders')).toHaveLength(width >= 1600 ? 1 : 0)
    act(() => tab(box, 'Заявки').click())
    expect(box.querySelectorAll('.ls-orders')).toHaveLength(1)
    const source = box.querySelector<HTMLElement>('tr[aria-label="Выбрать заявку V-001"]')!
    dragStart(source)
    expect(box.contains(source)).toBe(true)
    expect(box.querySelector('.ls-drag-layer .gantt')).not.toBeNull()
    dragEnd(source)
    expect(box.querySelector('.ls-drag-layer')).toBeNull()
  })

  it('places one active quick-filter set after Filters and keeps its selection across tabs', () => {
    const box = mount(<Editor workspace="planning" startOpen />)
    const toolbar = box.querySelector('.ls-tags')!
    const quick = toolbar.querySelector('.ls-filter')!
    expect(toolbar.firstElementChild?.className).toBe('ls-filter-trigger')
    expect(toolbar.children[1]).toBe(quick)
    expect(box.querySelectorAll('.ls-filter')).toHaveLength(1)
    expect(box.querySelector('.ls-orders .ls-filter')).toBeNull()
    const search = box.querySelector('input[type=search]')!
    expect(search.closest('.ls-head')).not.toBeNull()

    act(() => quick.querySelectorAll<HTMLButtonElement>('button')[1].click())
    expect(box.querySelectorAll('.ls-orders tbody tr')).toHaveLength(1)
    expect(box.querySelector('.ls-orders tbody')?.textContent).toContain('V-002')
    act(() => tab(box, 'Инженеры').click())
    expect(box.querySelector('.ls-filter')).toBeNull()
    expect(box.querySelectorAll('.ls-filter-trigger')).toHaveLength(1)
    act(() => tab(box, 'Заявки').click())
    expect(box.querySelector('.ls-filter button[aria-selected="true"]')?.textContent).toContain('не размещены')
    expect(box.querySelector('input[type=search]')).toBe(search)
  })

  it('maximizes every list tab, follows viewport resizing and restores the custom height', () => {
    let measure: () => void = () => undefined
    vi.stubGlobal('ResizeObserver', class {
      constructor(private callback: ResizeObserverCallback) {}
      observe(element: HTMLElement) {
        if (element.classList.contains('sh-center')) {
          measure = () => this.callback([], this as unknown as ResizeObserver)
        }
      }
      disconnect() {}
    })
    const box = mount(<Editor workspace="planning" startOpen />)
    let available = 800
    const height = () => Number(box.querySelector<HTMLOutputElement>('output')!.dataset.panelHeight)
    Object.defineProperty(box.querySelector('.sh-view'), 'offsetHeight', { get: () => Math.max(0, available - height()) })
    Object.defineProperty(box.querySelector('.ls-panel'), 'offsetHeight', { get: () => Math.min(available, height()) })
    const maximize = () => box.querySelector<HTMLButtonElement>('.ls-maximize')!
    act(() => maximize().click())
    expect(height()).toBe(800)
    expect(maximize().getAttribute('aria-pressed')).toBe('true')
    act(() => {
      available = 600
      measure()
    })
    expect(height()).toBe(600)
    act(() => tab(box, 'Расписание').click())
    expect(maximize().getAttribute('aria-pressed')).toBe('true')
    expect(box.querySelector('.sh-view-max')).toBeNull()
    expect(box.querySelector('.expand-controls > button')).toBeNull()
    const views = box.querySelectorAll<HTMLButtonElement>('.expand-controls .seg button')
    expect(views).toHaveLength(3)
    act(() => views[1].click())
    expect(box.querySelector('.sched-table')).not.toBeNull()
    expect(box.querySelector('.sched-gantt')).toBeNull()
    act(() => tab(box, 'Заявки').click())
    const source = box.querySelector<HTMLElement>('tr[aria-label="Выбрать заявку V-001"]')!
    dragStart(source)
    expect(box.querySelector('.ls-drag-layer .gantt')).not.toBeNull()
    dragEnd(source)
    act(() => tab(box, 'Расписание').click())
    expect(box.querySelector('.sched-table')).not.toBeNull()
    act(() => box.querySelector<HTMLButtonElement>('.expand-controls .seg button')!.click())
    act(() => {
      window.dispatchEvent(new KeyboardEvent('keydown', { code: 'KeyJ', key: 'j', ctrlKey: true, altKey: true, bubbles: true }))
    })
    expect(height()).toBe(300)
    expect(maximize().getAttribute('aria-pressed')).toBe('false')
    expect(maximize().getAttribute('aria-keyshortcuts')).toBe('Control+Alt+J')
    expect(maximize().title).toContain('Ctrl+Alt+J')

    act(() => maximize().click())
    act(() => box.querySelector<HTMLButtonElement>('.ls-head > button[aria-expanded]')!.click())
    expect(height()).toBe(300)
    expect(box.querySelector('.ls-maximize')).toBeNull()
    act(() => tab(box, 'Заявки').click())
    expect(maximize().getAttribute('aria-pressed')).toBe('false')
  })

  it('restores the old workspace height without carrying maximization into the next workspace', () => {
    vi.stubGlobal('ResizeObserver', class {
      observe() {}
      disconnect() {}
    })
    const box = mount(<Editor workspace="planning" startOpen />)
    Object.defineProperty(box.querySelector('.sh-view'), 'offsetHeight', { value: 500 })
    Object.defineProperty(box.querySelector('.ls-panel'), 'offsetHeight', { value: 300 })
    act(() => box.querySelector<HTMLButtonElement>('.ls-maximize')!.click())
    expect(box.querySelector<HTMLOutputElement>('output')!.dataset.panelHeight).toBe('800')
    act(() => root!.render(<Editor workspace="day" startOpen />))
    expect(box.querySelector('.ls-maximize')?.getAttribute('aria-pressed')).toBe('false')
    expect(box.querySelector<HTMLOutputElement>('output')!.dataset.panelHeight).toBe('300')
    act(() => root!.render(<Editor workspace="planning" startOpen />))
    expect(box.querySelector('.ls-maximize')?.getAttribute('aria-pressed')).toBe('false')
    expect(box.querySelector<HTMLOutputElement>('output')!.dataset.panelHeight).toBe('300')
  })

  it('moves between tabs with arrows, Home and End and wraps around', () => {
    const tabs = ['orders', 'engineers', 'schedule']
    expect(nextTab(tabs, 'orders', 'ArrowRight')).toBe('engineers')
    expect(nextTab(tabs, 'schedule', 'ArrowRight')).toBe('orders')
    expect(nextTab(tabs, 'orders', 'ArrowLeft')).toBe('schedule')
    expect(nextTab(tabs, 'engineers', 'Home')).toBe('orders')
    expect(nextTab(tabs, 'orders', 'End')).toBe('schedule')
    expect(nextTab(tabs, 'orders', 'Enter')).toBeNull()
  })

  it('renders the schedule tab in planning and day and not in analysis', () => {
    expect(tabNames(mount(<Editor workspace="planning" startOpen={false} />))).toEqual(['Заявки', 'Инженеры', 'Расписание'])
    act(() => root!.render(<Editor workspace="day" startOpen={false} />))
    expect(tabNames(host!)).toEqual(['Заявки', 'Инженеры', 'Расписание', 'События'])
    act(() => root!.render(<Editor workspace="analysis" startOpen={false} />))
    expect(tabNames(host!)).toEqual(['Заявки', 'Инженеры'])
  })

  it('adds the field data tab only in day execution mode', () => {
    setDayMode('execution')
    const box = mount(<Editor workspace="day" startOpen={false} real />)
    expect(tabNames(box)).toEqual(['Заявки', 'Инженеры', 'Расписание', 'События', 'Данные с поля'])

    act(() => root!.render(<Editor workspace="planning" startOpen={false} real />))
    expect(tabNames(host!)).not.toContain('Данные с поля')

    act(() => root!.render(<Editor workspace="day" startOpen={false} />))
    expect(tabNames(host!)).not.toContain('Данные с поля')
  })

  it('adds plugin panels as tabs after the schedule', () => {
    const box = mount(<Editor workspace="planning" startOpen plugins={[stressPlugin]} />)
    expect(tabNames(box)).toEqual(['Заявки', 'Инженеры', 'Расписание', 'Нагрузка'])
    act(() => tab(box, 'Нагрузка').click())
    expect(box.querySelector('[role=tabpanel]')?.textContent).toBe('нагрузка')
  })

  it('opens the collapsed lists on a tab click', () => {
    const box = mount(<Editor workspace="planning" startOpen={false} />)
    expect(box.querySelector('[role=tabpanel]')).toBeNull()

    act(() => tab(box, 'Инженеры').click())

    const panel = box.querySelector('[role=tabpanel]')!
    expect(panel.getAttribute('aria-labelledby')).toBe(tab(box, 'Инженеры').id)
    expect(tab(box, 'Инженеры').getAttribute('aria-controls')).toBe(panel.id)
    expect(tab(box, 'Инженеры').getAttribute('aria-selected')).toBe('true')
  })

  it('opens the Events tab and bottom panel when an emergency form is pending', async () => {
    vi.spyOn(api, 'workTypes').mockResolvedValue([{ priority: 'urgent', duration_min: 80, skill: 'emergency', work_type: 'Авария', priority_tier: 0 } as never])
    const box = mount(<Editor workspace="day" startOpen={false} emergencyForm />)
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)) })

    expect(box.querySelector('.ls-body')?.getAttribute('data-tab')).toBe('events')
    expect(box.querySelector('.ls-expand:not(.ls-maximize)')?.getAttribute('aria-expanded')).toBe('true')
    expect(box.querySelector('.ev-form .picked')?.textContent).toContain('55.70000, 37.60000')
  })

  it('moves the selection and focus between tabs from the keyboard with one tab stop', () => {
    const box = mount(<Editor workspace="analysis" startOpen />)
    const stops = () => [...box.querySelectorAll('.ls-tabs [role=tab]')].filter((item) => item.getAttribute('tabindex') === '0')
    expect(stops()).toEqual([tab(box, 'Заявки')])

    press(tab(box, 'Заявки'), 'ArrowRight')
    expect(document.activeElement).toBe(tab(box, 'Инженеры'))
    expect(tab(box, 'Инженеры').getAttribute('aria-selected')).toBe('true')
    expect(stops()).toEqual([tab(box, 'Инженеры')])

    press(tab(box, 'Инженеры'), 'Home')
    expect(document.activeElement).toBe(tab(box, 'Заявки'))
    press(tab(box, 'Заявки'), 'End')
    expect(document.activeElement).toBe(tab(box, 'Инженеры'))
    press(tab(box, 'Инженеры'), 'ArrowRight')
    expect(document.activeElement).toBe(tab(box, 'Заявки'))
    press(tab(box, 'Заявки'), 'ArrowLeft')
    expect(document.activeElement).toBe(tab(box, 'Инженеры'))
  })

  it('sends a row click to the editor selection and marks the row', () => {
    const box = mount(<Editor workspace="planning" startOpen />)
    const row = box.querySelector<HTMLElement>('tr[aria-label="Выбрать заявку V-002"]')!

    act(() => row.click())

    expect(box.querySelector('output')?.textContent).toBe('V-002')
    expect(inspectedItem(selectionOf('V-002', null))).toEqual({ kind: 'order', id: 'V-002' })
    expect(box.querySelector('tr[aria-current="true"]')).toBe(box.querySelector('tr[aria-label="Выбрать заявку V-002"]'))
  })

  it('selects a row from the keyboard only when the row itself has focus', () => {
    const box = mount(<Editor workspace="planning" startOpen />)
    const row = box.querySelector<HTMLElement>('tr[aria-label="Выбрать заявку V-001"]')!

    press(row.querySelector('b')!, 'Enter')
    expect(box.querySelector('output')?.textContent).toBe('')
    press(row, ' ')
    expect(box.querySelector('output')?.textContent).toBe('V-001')
  })

  it('counts the rows that the search leaves in each list', () => {
    const box = mount(<Editor workspace="planning" startOpen />)
    const search = box.querySelector<HTMLInputElement>('input[type=search]')!
    const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!

    act(() => {
      setter.call(search, 'улица 3')
      search.dispatchEvent(new Event('input', { bubbles: true }))
    })

    expect(tab(box, 'Заявки').textContent).toBe('Заявки1')
    expect(tab(box, 'Инженеры').textContent).toBe('Инженеры0')
  })

  it('keeps the dragged order row mounted and shows the schedule above it on narrow panels', () => {
    const box = mount(<Editor workspace="planning" startOpen />)
    const source = box.querySelector<HTMLElement>('tr[aria-label="Выбрать заявку V-001"]')!

    dragStart(source)

    expect(box.contains(source)).toBe(true)
    expect(tab(box, 'Заявки').getAttribute('aria-selected')).toBe('true')
    expect(tab(box, 'Расписание').getAttribute('aria-selected')).toBe('false')
    const layer = box.querySelector('.ls-drag-layer')
    expect(layer).not.toBeNull()
    expect(layer!.querySelector('.gantt')).not.toBeNull()

    dragEnd(source)

    expect(box.querySelector('.ls-drag-layer')).toBeNull()
  })

  it.each([false, true])('retains a drop refusal after the overlay unmounts, feasible candidate: %s', async (feasible) => {
    const reason = feasible ? 'Инженер уже занят другой заявкой' : 'Заявка не помещается в маршрут'
    const assign = vi.fn(async () => ({ ok: false, text: reason }))
    vi.stubGlobal('fetch', vi.fn(async (input) => ({ ok: true, json: async () => String(input).includes('/candidates/') ? [{
      engineer_id: 'E1', feasible, reason, position: 0, arrival: null, start: null,
      added_km: null, donor_removed_km: 0, total_delta_km: null, shifted: [], preview_routes: {},
    }] : {} })))
    const box = mount(<Editor workspace="planning" startOpen assign={assign} />)
    const source = box.querySelector<HTMLElement>('tr[aria-label="Выбрать заявку V-002"]')!
    await act(async () => dragStart(source))
    const target = box.querySelector('.ls-drag-layer .g-row')!
    expect(target).not.toBeNull()
    const drop = new Event('drop', { bubbles: true, cancelable: true })
    Object.defineProperty(drop, 'dataTransfer', { value: { getData: () => 'V-002' } })
    await act(async () => {
      target.dispatchEvent(drop)
      dragEnd(source)
    })

    expect(box.querySelector('.ls-drag-layer')).toBeNull()
    expect(box.querySelector('.ls-drag-refusal[role="status"]')?.textContent).toContain(reason)
    if (feasible) {
      expect(assign).toHaveBeenCalledTimes(1)
    } else {
      expect(assign).not.toHaveBeenCalled()
    }
    if (feasible) {
      act(() => box.querySelector<HTMLButtonElement>('.ls-drag-refusal button')!.click())
    } else {
      await act(async () => dragStart(source))
    }
    expect(box.querySelector('.ls-drag-refusal')).toBeNull()
  })
})

describe('global selection', () => {
  it('writes a list selection to the address and opens the same item in the inspector', () => {
    const selection = selectionOf('V-001', null)
    const url = readUrlState(writeUrlState(editorUrl(EMPTY, { dayId: 'demo', planId: 'p1', selection, at: null })))

    expect(url.selection).toEqual({ orders: ['V-001'], engineers: [] })
    expect(inspectedItem(url.selection)).toEqual({ kind: 'order', id: 'V-001' })
  })

  it('writes an engineer selection to the address and opens the same item in the inspector', () => {
    const selection = selectionOf(null, 'E1')
    const url = readUrlState(writeUrlState(editorUrl(EMPTY, { dayId: 'demo', planId: 'p1', selection, at: null })))

    expect(url.selection).toEqual({ orders: [], engineers: ['E1'] })
    expect(inspectedItem(url.selection)).toEqual({ kind: 'engineer', id: 'E1' })
  })

  it('marks the row selected on the map selection in the lists', () => {
    const html = renderToString(
      <OrdersTable
        scenario={scenario}
        plan={plan}
        filter="all"
        query=""
        selectedOrder="V-001"
        onSelectOrder={() => undefined}
        onGoToOrder={() => undefined}
        changed={new Set()}
        required={new Set()}
        onToggleRequired={() => undefined}
      />,
    )

    expect(html).toMatch(/class="ls-row selected"[^>]*aria-current="true" aria-label="Выбрать заявку V-001"/)
    expect(html).not.toMatch(/aria-current="true" aria-label="Выбрать заявку V-002"/)
    expect(html).not.toContain('—')
  })

  it('filters the order table by an address, a type and an engineer', () => {
    expect(visibleOrders(scenario, plan, 'all', new Set(), 'улица 3').map((order) => order.id)).toEqual(['V-002'])
    expect(visibleOrders(scenario, plan, 'all', new Set(), 'дозаказ').map((order) => order.id)).toEqual(['V-002'])
    expect(visibleOrders(scenario, plan, 'all', new Set(), 'инженер 1').map((order) => order.id)).toEqual(['V-001'])
    expect(visibleOrders(scenario, plan, 'unplaced', new Set(), '').map((order) => order.id)).toEqual(['V-002'])
  })
})


it('keeps interactive tag chips at least 24 pixels in each direction with row spacing', () => {
  const style = document.createElement('style')
  style.textContent = listsCss
  document.head.append(style)
  const rules = [...style.sheet!.cssRules].filter((rule): rule is CSSStyleRule => rule.type === CSSRule.STYLE_RULE)
  const interactive = rules.find((rule) => rule.selectorText === '.tag-chip.toggle, .tag-chip.removable')!
  const sizeToken = interactive.style.getPropertyValue('min-height').trim()
  expect(interactive.style.getPropertyValue('min-width').trim()).toBe(sizeToken)
  expect(sizeToken).toBe('var(--row-l)')
  expect(Number(tokensCss.match(/--row-l:\s*(\d+)px/)?.[1])).toBeGreaterThanOrEqual(24)
  for (const selector of ['.tag-chips', '.ls-tag-group']) {
    const rule = rules.find((item) => item.selectorText === selector)!
    expect(rule.style.getPropertyValue('row-gap')).toBe('var(--space-2)')
  }
  style.remove()
})
