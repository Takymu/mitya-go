// @vitest-environment jsdom
import { act, StrictMode, useState } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { runCommand } from '../src/commands/registry'
import { Schedule } from '../src/components/Schedule'
import { Inspector } from '../src/inspector/Inspector'
import { EngineerList } from '../src/lists/EngineerList'
import { OrdersTable } from '../src/lists/OrdersTable'
import { NO_DAY_TAGS } from '../src/lists/use-day-tags'
import * as client from '../src/kernel/client'
import type { Selection } from '../src/kernel/types'
import { EngineerLinkSection } from '../src/plugins/engineer-link/EngineerLinkSection'
import { EditorContext, type EditorContextValue } from '../src/shell/editor-context'
import { ObjectCommands } from '../src/shell/ObjectCommands'
import type { Engineer, Order, Plan, Scenario } from '../src/types'

vi.mock('../src/components/KernelFactors', () => ({ KernelFactors: () => null }))
vi.mock('../src/components/Stage2Details', () => ({ OrderDetails: () => null, EngineerDetails: () => null }))
vi.mock('../src/inspector/KernelExplanations', () => ({ KernelExplanations: () => null }))
vi.mock('../src/day/use-real-day', () => ({ useRealDay: () => ({ active: false, day: null, field: null }) }))
vi.mock('../src/map/useParking', () => ({ useParking: () => ({ data: null }) }))
vi.mock('../src/data/hooks', async (original) => ({ ...await original<typeof import('../src/data/hooks')>(), useKernelPlan: () => ({ data: null }) }))
vi.mock('../src/plugins/engineer-link/presence', () => ({ usePresence: () => [] }))

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

const engineer = { id: 'E1', name: 'Иванова', skills: ['local'], transport: 'car', shift_start: '09:00', shift_end: '18:00', start: { address: 'База', lat: 55.7, lon: 37.6 } } as Engineer
const order = { id: 'O1', address: 'Первый адрес', district: 'Центр', skill: 'local', work_type: 'Ремонт', duration_min: 30, window_start: '10:00', window_end: '12:00', priority: 'normal', priority_tier: 3, attributes: {} } as Order
const scenario = { id: 'D1', region: 'demo', office: engineer.start, engineers: [engineer, { ...engineer, id: 'E2', name: 'Петров' }], orders: [order, { ...order, id: 'O2', address: 'Второй адрес' }] } as unknown as Scenario
const plan = { id: 'P1', scenario_id: 'D1', params: { travel_model: 'kernel' }, routes: [{ engineer_id: 'E1', distance_km: 3, travel_min: 10, end_time: '12:00', stops: scenario.orders.map((item, index) => ({ order_id: item.id, seq: index + 1, arrival: '10:00', start: '10:00', finish: '10:30', departure: '10:30', wait_min: 0, late_min: 0, locked: false, travel_min: 5, travel_km: 1 })) }], unassigned: [], explanations: {}, metrics: {} } as unknown as Plan

const assigned = vi.fn(async () => ({ ok: true, text: 'Готово' }))
const pinned = vi.fn()
const mapOrder = vi.fn()
const mapPlace = vi.fn()
const route = vi.fn()
const compare = vi.fn()
const addTag = vi.fn(async () => true)
const copy = vi.fn(async () => undefined)
let root: Root | null = null
let host: HTMLElement | null = null
let toggleInspector: () => void
let selection: Selection

function Harness() {
  const [selected, setSelected] = useState<Selection>({ orders: ['O1'], engineers: [] })
  const [right, setRight] = useState(false)
  const [required, setRequired] = useState(new Set<string>())
  selection = selected
  toggleInspector = () => setRight((value) => !value)
  const selectOrder = (id: string | null) => setSelected({ orders: id ? [id] : [], engineers: [] })
  const selectEngineer = (id: string | null) => setSelected({ orders: [], engineers: id ? [id] : [] })
  const editor = {
    workspace: 'planning', view: { workspaceScenario: scenario, workspacePlan: plan, simMode: false }, plan, dayId: 'D1', selection: selected,
    selectOrder, selectEngineer, busy: false, review: null, hoverPlan: null, now: null, required,
    tags: { ...NO_DAY_TAGS, enabled: true, add: addTag }, kernelDayId: 'D1', kernel: { enabled: (id: string) => id === 'engineer-link' },
    panels: { right: { open: right }, toggle: () => setRight((value) => !value) },
    actions: { assign: assigned, togglePinned: (id: string) => { pinned(id); setRequired((current) => current.has(id) ? new Set([...current].filter((value) => value !== id)) : new Set([...current, id])) }, compare },
    changes: { unavailable: new Set(), last: null }, compared: { byId: {} }, cursor: null,
    map: { selectedOrder: selected.orders[0] ?? null, selectedEngineer: selected.engineers[0] ?? null, focusOrder: mapOrder, focusPlace: mapPlace, selectOrder, selectEngineer: (id: string) => { route(id); selectEngineer(id) }, setCandidate: vi.fn() },
  } as unknown as EditorContextValue

  return <EditorContext.Provider value={editor}><ObjectCommands>
    <OrdersTable scenario={scenario} plan={plan} filter="all" query="" selectedOrder={selected.orders[0] ?? null} onSelectOrder={selectOrder} onGoToOrder={mapOrder} changed={new Set()} required={required} onToggleRequired={editor.actions.togglePinned} />
    <EngineerList scenario={scenario} plan={plan} liveRoutes={null} selected={selected.engineers[0] ?? null} selectedOrder={null} onSelect={selectEngineer} onSelectOrder={selectOrder} simStates={null} unavailable={new Set()} group={null} onGoToPlace={mapPlace} filter={{ skills: [], transports: [] }} onFilter={vi.fn()} onHover={vi.fn()} expandSelected={false} />
    <Schedule dock scenario={scenario} plan={plan} now={null} nowLabel="" selectedOrder={null} selectedEngineer={null} changed={new Set()} unavailable={new Set()} busy={false} previewing={false} onSelectOrder={selectOrder} onGoToOrder={mapOrder} onSelectEngineer={selectEngineer} onAssign={assigned} />
    {right && <Inspector />}
    {right && selected.engineers.length > 0 && <EngineerLinkSection selection={selected} dayId="D1" planId="P1" planVersion={1} at={null} workspace="planning" />}
  </ObjectCommands></EditorContext.Provider>
}

beforeEach(async () => {
  vi.clearAllMocks()
  vi.spyOn(client, 'query').mockImplementation(async (name) => name === 'rating.engineer' ? { count: 0, score: 0 } as never : [] as never)
  vi.spyOn(client, 'command').mockResolvedValue({ result: { url: 'https://example.com/field/E2' } } as never)
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: copy } })
  Element.prototype.scrollIntoView = vi.fn()
  vi.stubGlobal('CSS', { escape: (value: string) => value })
  localStorage.clear()
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => root!.render(<StrictMode><Harness /></StrictMode>))
})

afterEach(async () => {
  await act(async () => root?.unmount())
  host?.remove()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

async function context(selector: string, keyboard?: string) {
  const element = host!.querySelector<HTMLElement>(selector)!
  expect(element).not.toBeNull()
  element.focus()
  await act(async () => element.dispatchEvent(keyboard
    ? new KeyboardEvent('keydown', { key: keyboard, shiftKey: keyboard === 'F10', bubbles: true })
    : new MouseEvent('contextmenu', { clientX: 120, clientY: 140, bubbles: true, cancelable: true })))
  return [...document.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')]
}

async function pick(label: string) {
  const item = [...document.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')].find((button) => button.textContent === label)!
  expect(item).not.toBeNull()
  expect(item.disabled).toBe(false)
  await act(async () => item.click())
}

it('opens the order menu on pointer and keyboard targets, including schedule bars, without using the previous selection', async () => {
  const labels = ['Открыть карточку', 'Показать на карте', 'Передать…', 'Закрепить', 'Снять с плана', 'Метки…', 'Копировать номер']
  const items = await context('.ls-row[data-context-id="O2"]')
  expect(items.map((item) => item.textContent)).toEqual(labels)
  expect(selection.orders).toEqual(['O1'])
  expect(document.activeElement).toBe(items[0])
  await pick('Показать на карте')
  expect(mapOrder).toHaveBeenLastCalledWith('O2')
  await context('.ls-row[data-context-id="O2"]', 'F10')
  await pick('Копировать номер')
  expect(copy).toHaveBeenLastCalledWith('O2')
  await context('.g-work[data-context-id="O2"]', 'ContextMenu')
  await pick('Закрепить')
  expect(pinned).toHaveBeenLastCalledWith('O2')
  expect((await context('.ls-row[data-context-id="O2"]')).map((item) => item.textContent)).toContain('Открепить')
  const row = host!.querySelector<HTMLElement>('.ls-row[data-context-id="O2"]')!
  const icon = row.querySelector('svg')!
  expect(icon).not.toBeNull()
  await act(async () => icon.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true })))
  await act(async () => document.activeElement!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })))
  expect(document.querySelector('[role="menu"]')).toBeNull()
  expect(document.activeElement).toBe(row)
})

it('opens the clicked card and transfer controls with the inspector closed, then consumes unassign once across remounts', async () => {
  await context('.ls-row[data-context-id="O2"]')
  await pick('Передать…')
  expect(selection.orders).toEqual(['O2'])
  expect(host!.querySelector('.in-body .cands')).not.toBeNull()
  await context('.in-open[data-context-id="O2"]', 'F10')
  await pick('Снять с плана')
  expect(assigned).toHaveBeenCalledTimes(1)
  expect(assigned).toHaveBeenCalledWith('O2', null, 'best')
  await act(async () => toggleInspector())
  await act(async () => toggleInspector())
  expect(assigned).toHaveBeenCalledTimes(1)
  expect(host!.querySelector('.in-body .cands')).toBeNull()
})

it('focuses the clicked order tag editor and uses the displayed address in its address menu', async () => {
  await context('.ls-row[data-context-id="O2"]')
  await pick('Метки…')
  const input = host!.querySelector<HTMLInputElement>('.in-body .tag-editor input')!
  expect(document.activeElement).toBe(input)
  const items = await context('.in-body [data-context-kind="address"]')
  expect(items.map((item) => item.textContent)).toEqual(['Показать на карте', 'Копировать адрес'])
  await pick('Копировать адрес')
  expect(copy).toHaveBeenLastCalledWith('Второй адрес')
})

it('runs engineer route, comparison, tags, clipboard and link issuance against the clicked engineer once', async () => {
  const selector = '.eng-row[data-context-id="E2"]'
  const items = await context(selector, 'ContextMenu')
  expect(items.map((item) => item.textContent)).toEqual(['Открыть карточку', 'Показать только его маршрут', 'Сравнить с базовым', 'Выдать ссылку', 'Метки…', 'Копировать имя'])
  await pick('Показать только его маршрут')
  expect(route).toHaveBeenLastCalledWith('E2')
  await context(selector)
  await pick('Сравнить с базовым')
  expect(compare).toHaveBeenLastCalledWith('baseline', 'P1')
  await context(selector)
  await pick('Копировать имя')
  expect(copy).toHaveBeenLastCalledWith('Петров')
  await context(selector)
  await pick('Метки…')
  expect(document.activeElement).toBe(host!.querySelector('.in-body .tag-editor input'))
  await context('.in-open[data-context-id="E2"]')
  await pick('Выдать ссылку')
  expect(client.command).toHaveBeenCalledTimes(1)
  expect(client.command).toHaveBeenCalledWith({ name: 'engineer-link.issue', day_id: 'D1', args: { engineer_id: 'E2', page_origin: window.location.origin } })
  await act(async () => toggleInspector())
  await act(async () => toggleInspector())
  expect(client.command).toHaveBeenCalledTimes(1)
})

it('accepts a specific engineer address and refuses missing points without falling back to a selected order', async () => {
  const target = { kind: 'address', id: 'E2', address: 'База Петрова', point: [55.8, 37.7] }
  await act(async () => { expect(runCommand('object.address.map', target)).toBe(true) })
  expect(mapPlace).toHaveBeenLastCalledWith([55.8, 37.7])
  await act(async () => { expect(runCommand('object.address.copy', target)).toBe(true) })
  expect(copy).toHaveBeenLastCalledWith('База Петрова')
  expect(runCommand('object.address.map', { ...target, point: undefined })).toBe(false)
  expect(mapOrder).not.toHaveBeenCalled()
  expect(runCommand('object.order.unassign', 'missing')).toBe(false)
})
