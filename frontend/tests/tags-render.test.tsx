// @vitest-environment jsdom
import { act, useState, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useUndoCommand } from '../src/commands/undo'
import { command, KernelError, query } from '../src/kernel/client'
import { kernelOf } from '../src/kernel/useKernel'
import type { PluginStatus } from '../src/kernel/types'
import { TagEditor } from '../src/inspector/TagEditor'
import { ListsPanel } from '../src/lists/ListsPanel'
import { tagIndex, type DayTag } from '../src/lists/tags-filter'
import { NO_DAY_TAGS, useDayTags, type DayTags } from '../src/lists/use-day-tags'
import { EditorContext, type EditorContextValue } from '../src/shell/editor-context'
import { SlotContextProvider } from '../src/slots/Slot'
import { readUrlState } from '../src/state/url-state'
import { NO_FILTER, type EngineerFilter } from '../src/engineer-filter'
import type { Plan, Scenario } from '../src/types'
import type { SimStatus } from '../src/sim'
import type { SlotProps } from '../src/slots/types'

vi.mock('../src/kernel/client', async (importOriginal) => {
  const actual = await importOriginal<typeof import('../src/kernel/client')>()
  return { ...actual, query: vi.fn(), command: vi.fn() }
})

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
      external_id: '74199',
      address: 'г. Москва, улица 3, дом 4',
      address_normalized: 'улица 3, дом 4',
      district: 'Юг',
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
  routes: [{ engineer_id: 'E1', distance_km: 4, travel_min: 20, stops: [{ order_id: 'V-001', seq: 1, travel_km: 4, travel_min: 20, arrival: '09:40', wait_min: 20, start: '10:00', finish: '11:00', locked: false, late_min: 0, departure: '09:20' }] }],
  unassigned: [],
} as unknown as Plan

const TAG_STATUS = { enabled: true, manifest: { id: 'tags', frontend: false } } as unknown as PluginStatus
const KERNEL = kernelOf({ state: 'on', plugins: [TAG_STATUS] } as never)
const SLOT_PROPS: SlotProps = { dayId: 'demo', planId: 'p1', planVersion: 1, selection: { orders: [], engineers: [] }, at: null, workspace: 'planning' }

interface SharedFilters {
  filter: EngineerFilter
  onFilter: (filter: EngineerFilter) => void
  status: SimStatus | null
  onStatus: (status: SimStatus | null) => void
}

function listsEditor(tags: DayTags = NO_DAY_TAGS, shared?: SharedFilters) {
  const editor = {
    workspace: shared ? 'day' : 'planning',
    view: {
      workspaceScenario: scenario,
      workspacePlan: shared ? null : plan,
      displayPlan: plan,
      simMode: Boolean(shared),
      simView: { states: [], byId: {}, group: null, unavailable: new Set(), statusFilter: shared?.status, setStatusFilter: shared?.onStatus },
    },
    live: { liveRoutes: null },
    sim: { events: [] },
    map: {
      queueFilter: 'all',
      setQueueFilter: () => undefined,
      selectedOrder: null,
      selectOrder: () => undefined,
      selectedEngineer: null,
      selectEngineer: () => undefined,
      focusOrder: () => undefined,
      focusPlace: () => undefined,
      engineerFilter: shared?.filter ?? NO_FILTER,
      setEngineerFilter: shared?.onFilter ?? (() => undefined),
      setHoverEngineer: () => undefined,
    },
    changes: { changed: new Set(), unavailable: new Set() },
    cursor: null,
    now: null,
    actions: { togglePinned: () => undefined, changeSettings: () => undefined },
    required: new Set(),
    selection: { orders: [], engineers: [] },
    kernel: KERNEL,
    kernelDayId: null,
    tags,
    panels: { bottom: { open: true, size: 320 }, toggle: () => undefined },
  } as unknown as EditorContextValue

  return (
    <SlotContextProvider value={SLOT_PROPS} kernel={KERNEL}>
      <EditorContext.Provider value={editor}>
        <ListsPanel />
      </EditorContext.Provider>
    </SlotContextProvider>
  )
}

interface HarnessProps {
  dayId?: string
  showEditor?: boolean
  routeUndo?: () => Promise<void>
  routeEnabled?: boolean
}

function TagsHarness({ dayId = 'demo', showEditor = true, routeUndo = async () => undefined, routeEnabled = false }: HarnessProps) {
  const tags = useDayTags(dayId, KERNEL)
  useUndoCommand({ tags, routeUndo, routeEnabled, busy: false })
  const editor = { tags } as unknown as EditorContextValue
  return <EditorContext.Provider value={editor}>{showEditor && <TagEditor kind="order" id="V-001" />}</EditorContext.Provider>
}

function ownTagSet(): DayTags {
  const groups: DayTag[] = [{ tag: 'Срочно', targets: [{ target_kind: 'order', target_id: 'V-002' }] }]
  return { ...NO_DAY_TAGS, enabled: true, groups, index: tagIndex(groups) }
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

async function flush() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0))
  })
}

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
  vi.clearAllMocks()
})

beforeEach(() => {
  window.history.replaceState(null, '', '/')
  vi.mocked(query).mockImplementation(async (name: string) => {
    if (name === 'kernel.day') {
      return { day_id: 'demo' } as never
    }
    return [{ tag: 'Срочно', count: 1, orders: 1, engineers: 0, targets: [{ target_kind: 'order', target_id: 'V-002' }] }] as never
  })
  vi.mocked(command).mockResolvedValue({ seq: 1, day_id: 'demo', plan_id: null, version: null, result: {} })
})

const shownOrders = (box: HTMLElement) => [...box.querySelectorAll('tr[aria-label^="Выбрать заявку"]')].map((row) => row.getAttribute('aria-label'))
const tagButtons = (box: HTMLElement) => [...box.querySelectorAll<HTMLButtonElement>('.ls-tags button[aria-pressed]')]
const filterTrigger = (box: HTMLElement) => box.querySelector<HTMLButtonElement>('.ls-filter-trigger')!
const tagButton = (box: HTMLElement, label: string) => {
  if (filterTrigger(box).getAttribute('aria-expanded') !== 'true') {
    act(() => filterTrigger(box).click())
  }
  return tagButtons(box).find((button) => button.textContent === label)!
}

function SharedFiltersHarness() {
  const [filter, onFilter] = useState<EngineerFilter>({ skills: ['local'], transports: [] })
  const [status, onStatus] = useState<SimStatus | null>(null)
  return <>{listsEditor(ownTagSet(), { filter, onFilter, status, onStatus })}<output>{JSON.stringify({ filter, status })}</output></>
}

function press(target: Element, key: string) {
  act(() => {
    target.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }))
  })
}

function typeTag(box: HTMLElement, value: string): HTMLInputElement {
  const input = box.querySelector<HTMLInputElement>('input[type=text]')!
  const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!
  act(() => {
    setter.call(input, value)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
  return input
}

async function submitTag(box: HTMLElement, value: string): Promise<HTMLInputElement> {
  const input = typeTag(box, value)
  await act(async () => {
    box.querySelector<HTMLButtonElement>('button[type=submit]')!.click()
    await new Promise((resolve) => setTimeout(resolve, 0))
  })
  return input
}

async function undoFromKeyboard(): Promise<void> {
  await act(async () => {
    document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'z', code: 'KeyZ', ctrlKey: true, bubbles: true }))
    await new Promise((resolve) => setTimeout(resolve, 0))
  })
}

describe('tag filter in the lists', () => {
  it('filters rows by a tag from a click and writes the selection to the address', () => {
    const box = mount(listsEditor())
    expect(shownOrders(box)).toHaveLength(2)

    const local = tagButton(box, 'Локальные работы')
    act(() => local.click())

    expect(shownOrders(box)).toEqual(['Выбрать заявку V-001'])
    expect(readUrlState(window.location.search).tags).toEqual(['skill:local'])
    expect(tagButton(box, 'Локальные работы').getAttribute('aria-pressed')).toBe('true')
  })

  it('ignores an own tag left in the address when the tags plugin is off', () => {
    window.history.replaceState(null, '', `/?tag=${encodeURIComponent('own:Срочно')}`)
    const box = mount(listsEditor())

    expect(shownOrders(box)).toHaveLength(2)
  })

  it('toggles a tag from the keyboard with Enter and Space', () => {
    const box = mount(listsEditor())
    const local = tagButton(box, 'Локальные работы')

    press(local, 'Enter')
    expect(local.getAttribute('aria-pressed')).toBe('true')
    expect(shownOrders(box)).toEqual(['Выбрать заявку V-001'])

    press(local, ' ')
    expect(local.getAttribute('aria-pressed')).toBe('false')
    expect(shownOrders(box)).toHaveLength(2)
  })

  it('reads an uppercase own tag from the address and toggles its canonical form', () => {
    window.history.replaceState(null, '', `/?tag=${encodeURIComponent('own:СРОЧНО')}`)
    const box = mount(listsEditor(ownTagSet()))

    expect(tagButton(box, 'Срочно').getAttribute('aria-pressed')).toBe('true')
    expect(shownOrders(box)).toEqual(['Выбрать заявку V-002'])

    act(() => tagButton(box, 'Срочно').click())
    expect(readUrlState(window.location.search).tags).toEqual([])
    expect(shownOrders(box)).toHaveLength(2)

    act(() => tagButton(box, 'Срочно').click())
    expect(readUrlState(window.location.search).tags).toEqual(['own:срочно'])
    expect(tagButton(box, 'Срочно').getAttribute('aria-pressed')).toBe('true')
  })
})

describe('shared filters panel', () => {
  it('keeps one deduplicated filter selection across Engineers, Schedule and Events', () => {
    window.history.replaceState(null, '', '/?tag=skill%3Alocal')
    const box = mount(<SharedFiltersHarness />)
    const count = () => filterTrigger(box).querySelector('.ls-filter-count')?.textContent
    const pickTab = (id: string) => act(() => box.querySelector<HTMLButtonElement>(`#ls-tab-${id}`)!.click())

    expect(count()).toBe('1')
    expect(box.querySelector('.ls-filter-panel')).toBeNull()
    act(() => filterTrigger(box).click())
    expect([...box.querySelectorAll('legend')].map((legend) => legend.textContent)).toEqual(['Навык', 'Транспорт', 'Метки', 'Статус'])
    expect(tagButton(box, 'Локальные работы').getAttribute('aria-pressed')).toBe('true')

    act(() => tagButton(box, 'автомобиль').click())
    expect(readUrlState(window.location.search).tags).toEqual(['skill:local', 'transport:car'])
    expect(box.querySelector('output')?.textContent).toContain('"transports":["car"]')
    act(() => tagButton(box, 'Срочно').click())
    act(() => tagButton(box, 'в пути').click())
    expect(count()).toBe('4')
    expect(box.querySelector('output')?.textContent).toContain('"status":"moving"')
    expect(readUrlState(window.location.search).tags).not.toContain('status:engineer-moving')

    press(tagButton(box, 'в пути'), 'Escape')
    expect(box.querySelector('.ls-filter-panel')).toBeNull()
    expect(document.activeElement).toBe(filterTrigger(box))
    for (const tab of ['engineers', 'schedule', 'events']) {
      pickTab(tab)
      expect(box.querySelectorAll('.ls-filter-trigger')).toHaveLength(1)
      expect(box.querySelector('.eng-filter')).toBeNull()
      expect(count()).toBe('4')
      expect(tagButton(box, 'Локальные работы').getAttribute('aria-pressed')).toBe('true')
      expect(tagButton(box, 'Срочно').getAttribute('aria-pressed')).toBe('true')
      press(tagButton(box, 'в пути'), 'Escape')
    }

    act(() => box.querySelector<HTMLButtonElement>('.ls-applied-filters button[title="автомобиль"]')!.click())
    expect(count()).toBe('3')
    expect(box.querySelector('output')?.textContent).toContain('"transports":[]')
    act(() => box.querySelector<HTMLButtonElement>('.ls-tags > .ls-tags-clear')!.click())
    expect(count()).toBe('0')
    expect(readUrlState(window.location.search).tags).toEqual([])
    expect(box.querySelector('output')?.textContent).toContain('"status":null')
  })

  it('dismisses the panel on an outside pointer action', () => {
    const box = mount(listsEditor())
    act(() => filterTrigger(box).click())
    expect(box.querySelector('.ls-filter-panel')).not.toBeNull()
    act(() => document.body.dispatchEvent(new Event('pointerdown', { bubbles: true })))
    expect(filterTrigger(box).getAttribute('aria-expanded')).toBe('false')
  })
})

describe('tag editor in the inspector', () => {
  it('hides custom tags when the day is not known to the kernel', async () => {
    vi.mocked(query).mockImplementation(async (name: string) => {
      if (name === 'kernel.day') {
        throw new KernelError(404, { reasons: [{ key: 'kernel.day.missing', params: { day: 'legacy' } }] })
      }
      return [] as never
    })

    const box = mount(<TagsHarness dayId="legacy" />)
    await flush()

    expect(box.querySelector('.tag-editor')).toBeNull()
    expect(vi.mocked(query).mock.calls.some(([name]) => name === 'tags.list')).toBe(false)
  })

  it('adds a tag through tags.add with the target and the day', async () => {
    const box = mount(<TagsHarness />)
    await flush()

    await submitTag(box, 'Проверить')

    expect(command).toHaveBeenCalledWith({ name: 'tags.add', args: { target_kind: 'order', target_id: 'V-001', tag: 'Проверить' }, day_id: 'demo' })
  })

  it('focuses the tag input after a successful addition', async () => {
    const box = mount(<TagsHarness />)
    await flush()

    const input = await submitTag(box, 'Проверить')

    expect(document.activeElement).toBe(input)
  })

  it('undoes the last tag edit through kernel.undo on Ctrl+Z', async () => {
    const box = mount(<TagsHarness />)
    await flush()
    await submitTag(box, 'Проверить')
    vi.mocked(command).mockClear()

    await undoFromKeyboard()

    expect(command).toHaveBeenCalledWith({ name: 'kernel.undo', args: {}, day_id: 'demo' })
  })

  it('does not offer the previous day tag undo after changing days', async () => {
    const box = mount(<TagsHarness />)
    await flush()
    await submitTag(box, 'Проверить')

    act(() => root!.render(<TagsHarness dayId="other-day" />))
    await flush()
    vi.mocked(command).mockClear()
    await undoFromKeyboard()

    expect(command).not.toHaveBeenCalled()
  })

  it('leaves Ctrl+Z inside the tag input to the browser', async () => {
    const routeUndo = vi.fn(async () => undefined)
    const box = mount(<TagsHarness routeUndo={routeUndo} routeEnabled />)
    await flush()
    const input = await submitTag(box, 'Проверить')
    vi.mocked(command).mockClear()

    await act(async () => {
      input.focus()
      input.dispatchEvent(new KeyboardEvent('keydown', { key: 'z', code: 'KeyZ', ctrlKey: true, bubbles: true }))
      await new Promise((resolve) => setTimeout(resolve, 0))
    })

    expect(command).not.toHaveBeenCalled()
    expect(routeUndo).not.toHaveBeenCalled()
  })

  it('undoes a tag after the inspector card is gone', async () => {
    const routeUndo = vi.fn(async () => undefined)
    const box = mount(<TagsHarness routeUndo={routeUndo} routeEnabled />)
    await flush()
    await submitTag(box, 'Проверить')
    vi.mocked(command).mockClear()

    act(() => root!.render(<TagsHarness routeUndo={routeUndo} routeEnabled showEditor={false} />))
    await flush()
    await undoFromKeyboard()

    expect(command).toHaveBeenCalledWith({ name: 'kernel.undo', args: {}, day_id: 'demo' })
    expect(routeUndo).not.toHaveBeenCalled()
  })

  it('sends one kernel.undo after a tag and a route edit and does not choose between them', async () => {
    const routeUndo = vi.fn(async () => undefined)
    const box = mount(<TagsHarness routeUndo={routeUndo} />)
    await flush()
    await submitTag(box, 'Проверить')
    act(() => root!.render(<TagsHarness routeUndo={routeUndo} routeEnabled />))
    await flush()
    vi.mocked(command).mockClear()

    await undoFromKeyboard()

    expect(vi.mocked(command).mock.calls.map(([call]) => call.name)).toEqual(['kernel.undo'])
    expect(command).toHaveBeenCalledWith({ name: 'kernel.undo', args: {}, day_id: 'demo' })
    expect(routeUndo).not.toHaveBeenCalled()
  })

  it('falls back to the route undo when the kernel does not know the day', async () => {
    vi.mocked(query).mockImplementation(async (name: string) => {
      if (name === 'kernel.day') {
        throw new KernelError(404, { reasons: [{ key: 'kernel.day.missing', params: { day: 'legacy' } }] })
      }
      return [] as never
    })
    const routeUndo = vi.fn(async () => undefined)
    mount(<TagsHarness dayId="legacy" routeUndo={routeUndo} routeEnabled />)
    await flush()

    await undoFromKeyboard()

    expect(routeUndo).toHaveBeenCalledTimes(1)
    expect(command).not.toHaveBeenCalled()
  })

  it('sends kernel.undo on every Ctrl+Z while the kernel path is active', async () => {
    const box = mount(<TagsHarness />)
    await flush()
    await submitTag(box, 'Первая')
    await submitTag(box, 'Вторая')
    vi.mocked(command).mockClear()

    await undoFromKeyboard()
    await undoFromKeyboard()

    expect(vi.mocked(command).mock.calls.map(([call]) => call.name)).toEqual(['kernel.undo', 'kernel.undo'])
  })

  it('leaves the editor enabled when the day changes during a pending tag request', async () => {
    let resolveAdd: ((value: unknown) => void) | undefined
    vi.mocked(command).mockImplementation(() => new Promise((resolve) => {
      resolveAdd = resolve
    }) as never)
    const box = mount(<TagsHarness dayId="day-a" />)
    await flush()

    typeTag(box, 'Проверить')
    act(() => box.querySelector<HTMLButtonElement>('button[type=submit]')!.click())

    act(() => root!.render(<TagsHarness dayId="day-b" />))
    await flush()
    expect(box.querySelector('.tag-editor')).not.toBeNull()

    typeTag(box, 'Новая')
    expect(box.querySelector<HTMLButtonElement>('button[type=submit]')!.disabled).toBe(false)

    await act(async () => {
      resolveAdd?.({ seq: 1, day_id: 'day-a', plan_id: null, version: null, result: {} })
      await new Promise((resolve) => setTimeout(resolve, 0))
    })

    expect(box.querySelector('.tag-editor')).not.toBeNull()
    expect(box.querySelector<HTMLButtonElement>('.tag-editor-suggestions button')!.disabled).toBe(false)
    typeTag(box, 'Снова')
    expect(box.querySelector<HTMLButtonElement>('button[type=submit]')!.disabled).toBe(false)
  })

  it('ignores an older tags.list answer that arrives after a newer one', async () => {
    const pending: ((value: unknown) => void)[] = []
    vi.mocked(query).mockImplementation((name: string) => {
      if (name === 'kernel.day') {
        return Promise.resolve({ day_id: 'demo' }) as never
      }
      return new Promise((resolve) => pending.push(resolve)) as never
    })

    const box = mount(<TagsHarness />)
    await flush()
    expect(pending).toHaveLength(1)
    await submitTag(box, 'Новая')
    expect(pending).toHaveLength(2)

    await act(async () => {
      pending[1]([{ tag: 'Новая', targets: [{ target_kind: 'order', target_id: 'V-001' }] }])
      await new Promise((resolve) => setTimeout(resolve, 0))
    })
    await act(async () => {
      pending[0]([{ tag: 'Старая', targets: [{ target_kind: 'order', target_id: 'V-001' }] }])
      await new Promise((resolve) => setTimeout(resolve, 0))
    })

    const chips = [...box.querySelectorAll('.tag-editor .tag-chip')].map((chip) => chip.textContent).join(' ')
    expect(chips).toContain('Новая')
    expect(chips).not.toContain('Старая')
  })

  it('keeps the tags of the day that is open when answers arrive out of order', async () => {
    const pending: ((value: unknown) => void)[] = []
    vi.mocked(query).mockImplementation((name: string) => {
      if (name === 'kernel.day') {
        return Promise.resolve({ day_id: 'demo' }) as never
      }
      return new Promise((resolve) => pending.push(resolve)) as never
    })

    const box = mount(<TagsHarness dayId="day-a" />)
    await flush()
    expect(pending).toHaveLength(1)
    act(() => root!.render(<TagsHarness dayId="day-b" />))
    await flush()
    expect(pending).toHaveLength(2)

    await act(async () => {
      pending[1]([{ tag: 'Метка дня Б', targets: [{ target_kind: 'order', target_id: 'V-001' }] }])
      await new Promise((resolve) => setTimeout(resolve, 0))
    })
    await act(async () => {
      pending[0]([{ tag: 'Метка дня А', targets: [{ target_kind: 'order', target_id: 'V-001' }] }])
      await new Promise((resolve) => setTimeout(resolve, 0))
    })

    expect(box.textContent).toContain('Метка дня Б')
    expect(box.textContent).not.toContain('Метка дня А')
  })
})
