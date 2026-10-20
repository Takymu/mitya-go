// @vitest-environment jsdom
import { act, useState } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import L from 'leaflet'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { registerCommand } from '../src/commands/registry'
import { MapContextMenu, MapPointDetails } from '../src/components/MapContextMenu'
import { MapView } from '../src/components/MapView'
import { useEmergencyTool } from '../src/day/emergency-tool'
import { KERNEL_OFF } from '../src/kernel/useKernel'
import { EditorContext, type EditorContextValue } from '../src/shell/editor-context'
import { SlotContextProvider } from '../src/slots/Slot'
import { ToolBar } from '../src/tools/ToolBar'
import { currentMarks, resetMarks } from '../src/tools/builtin-tools'
import { currentRuler, resetRuler } from '../src/tools/ruler-store'
import { activeToolId, SELECT_TOOL, setActiveTool } from '../src/tools/registry'
import type { Plan, Scenario } from '../src/types'
import { useMapInteraction, type MapMenuTarget } from '../src/useMapInteraction'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

const point: [number, number] = [55.75, 37.62]
const scenario = {
  id: 'demo',
  office: { address: 'Офис', lat: point[0], lon: point[1] },
  orders: [
    { id: 'O1', address: 'Ближний адрес', address_normalized: '', district: 'Район 1', lat: 55.751, lon: 37.62, priority: 'normal', skill: 'local', window_start: '09:00', window_end: '18:00', duration_min: 30 },
    { id: 'O2', address: 'Дальний адрес', address_normalized: '', district: 'Район 2', lat: 55.9, lon: 37.62, priority: 'normal', skill: 'local', window_start: '09:00', window_end: '18:00', duration_min: 30 },
  ],
  engineers: [
    { id: 'E1', name: 'Анна Иванова', transport: 'car', skills: ['local'], start: { lat: 55.9, lon: 37.62, address: 'База' }, shift_start: '09:00', shift_end: '18:00' },
    { id: 'E2', name: 'Иван Петров', transport: 'car', skills: ['local'], start: { lat: 55.76, lon: 37.62, address: 'База' }, shift_start: '09:00', shift_end: '18:00' },
  ],
} as Scenario
const plan = {
  id: 'p1', scenario_id: 'demo', unassigned: [],
  routes: [
    { engineer_id: 'E1', stops: [{ order_id: 'O1', seq: 1, arrival: '10:00', start: '10:00', finish: '10:30', departure: '09:50', travel_min: 10, locked: false }] },
    { engineer_id: 'E2', stops: [{ order_id: 'O2', seq: 1, arrival: '11:00', start: '11:00', finish: '11:30', departure: '10:50', travel_min: 10, locked: false }] },
  ],
} as Plan

let root: Root
let host: HTMLDivElement
let trigger: HTMLButtonElement
let editor: EditorContextValue
const releases: (() => void)[] = []

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', class { observe() {} disconnect() {} })
  L.Browser.svg = true
  resetRuler()
  resetMarks()
  host = document.createElement('div')
  trigger = document.createElement('button')
  document.body.append(trigger, host)
  root = createRoot(host)
})

afterEach(() => {
  act(() => root.unmount())
  setActiveTool(SELECT_TOOL)
  resetMarks()
  resetRuler()
  releases.splice(0).forEach((release) => release())
  host.remove()
  trigger.remove()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

function EmergencyRegistration() {
  useEmergencyTool(true)
  return null
}

function Harness({ kind = 'point', workspace = 'planning', fullMap = false, selectedOrder = null, selectedEngineer = null, baseline = false, busy = false }: {
  kind?: MapMenuTarget['kind']
  workspace?: 'planning' | 'day'
  fullMap?: boolean
  selectedOrder?: string | null
  selectedEngineer?: string | null
  baseline?: boolean
  busy?: boolean
}) {
  const map = useMapInteraction()
  const [open, setOpen] = useState(true)
  const [isolated, setIsolated] = useState<string | null>(null)
  editor = {
    workspace, plan, scenario, busy, now: null, map, kernel: KERNEL_OFF, kernelDayId: null,
    cursor: null, required: new Set(), sim: { busy: false, clock: 540 },
    selectOrder: vi.fn(map.selectOrder), selectEngineer: vi.fn(map.selectEngineer),
    actions: { assign: vi.fn(async () => ({ ok: true, text: '' })), unassign: vi.fn(async () => ({ ok: true, text: '' })), togglePinned: vi.fn(), compare: vi.fn() },
    panels: { right: { open: false }, bottom: { open: false }, toggle: vi.fn() },
    compared: { byId: baseline ? { p1: { baseline: { id: 'base' } } } : {} },
    view: { workspaceScenario: scenario, workspacePlan: plan, shownRoutes: null, simView: { form: null, setPicked: vi.fn(), setForm: vi.fn() } },
  } as unknown as EditorContextValue
  const selection = { orders: map.selectedOrder ? [map.selectedOrder] : [], engineers: [] }
  return <EditorContext.Provider value={editor}>
    <SlotContextProvider kernel={KERNEL_OFF} plugins={[]} value={{ workspace, dayId: null, planId: plan.id, planVersion: null, selection, at: null }}>
      <ToolBar />
      {workspace === 'day' && <EmergencyRegistration />}
      {fullMap ? <MapView scenario={scenario} plan={plan} routesOverride={null} geometry={{ available: true, routes: { E1: [[55.9, 37.62], [55.751, 37.62]], E2: [[55.76, 37.62], [55.9, 37.62]] }, legs: {}, source: 'road' } as never} roadLegs={null}
        selectedOrder={selectedOrder} selectedEngineer={selectedEngineer} changed={new Set()} preview={null} focus={null} placeFocus={null} required={new Set()} onToggleRequired={editor.actions.togglePinned}
        sim={null} pickPoint={null} pickedPoint={null} onSelectOrder={editor.selectOrder} onSelectEngineer={editor.selectEngineer} colorMode="engineer" onColorMode={() => undefined} hoverEngineer={null} dimmed={new Set()} />
        : open && <MapContextMenu target={{ kind, id: kind === 'order' ? 'O1' : kind === 'engineer' ? 'E1' : undefined, point, x: 100, y: 120, returnFocus: trigger }} onClose={() => setOpen(false)} onInspect={vi.fn()} onCopy={vi.fn()} isolated={isolated} onIsolate={setIsolated} />}
    </SlotContextProvider>
  </EditorContext.Provider>
}

async function mount(props: Parameters<typeof Harness>[0] = {}) {
  await act(async () => root.render(<Harness {...props} />))
}

function action(label: string) {
  const button = [...document.querySelectorAll<HTMLButtonElement>('[role="menuitem"]')].find((item) => item.textContent === label)
  if (!button) {
    throw new Error(`Missing menu action ${label}`)
  }
  return button
}

async function click(label: string) {
  await act(async () => action(label).click())
}

function openPoint() {
  const map = host.querySelector<HTMLElement>('.leaflet-container')!
  act(() => map.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 100, clientY: 100 })))
}

describe('map context menu', () => {
  it('uses the shared menu keyboard navigation and preserves a seeded ruler after tool activation', async () => {
    await mount()
    expect(document.activeElement).toBe(action('Что здесь?'))
    act(() => document.activeElement!.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true, cancelable: true })))
    expect(document.activeElement).toBe(action('Линейка отсюда'))
    await click('Линейка отсюда')
    expect(activeToolId()).toBe('ruler')
    expect(currentRuler().draft?.points).toEqual([{ lat: point[0], lon: point[1] }])
    expect(document.querySelector('[role="menu"]')).toBeNull()
    expect(document.activeElement).toBe(trigger)
  })

  it('starts the existing transfer tool and keeps its selected order after activation', async () => {
    await mount({ kind: 'order' })
    await click('Передать…')
    expect(activeToolId()).toBe('move')
    expect(currentMarks().moving).toBe('O1')
    expect(editor.map.selectedOrder).toBe('O1')
    expect(editor.actions.assign).not.toHaveBeenCalled()
  })

  it('starts the existing removal confirmation without writing a plan immediately', async () => {
    await mount({ kind: 'order' })
    await click('Снять с плана')
    expect(currentMarks().pending).toEqual({ orderId: 'O1', engineerId: null })
    expect(editor.actions.unassign).not.toHaveBeenCalled()
    expect(host.querySelector('.tl-confirm')).not.toBeNull()
  })

  it('routes pin and list actions through the existing edit and reveal commands', async () => {
    await mount({ kind: 'order' })
    const togglePinned = editor.actions.togglePinned
    await click('Закрепить')
    expect(togglePinned).toHaveBeenCalledWith('O1')
    await act(async () => root.render(<Harness key="list" kind="order" />))
    const reveal = vi.fn()
    act(() => releases.push(registerCommand({ id: 'shell.lists.order', title: 'Show order', run: reveal })))
    await click('Показать в списке')
    expect(reveal).toHaveBeenCalledWith('O1')
  })

  it('disables edits while busy and does not offer a missing baseline', async () => {
    await mount({ kind: 'order', busy: true })
    expect(action('Передать…').disabled).toBe(true)
    expect(action('Закрепить').disabled).toBe(true)
    expect(action('Снять с плана').disabled).toBe(true)
    await act(async () => root.render(<Harness key="engineer" kind="engineer" />))
    expect(document.querySelector('[role="menu"]')?.textContent).not.toContain('Сравнить с базовым')
  })

  it('compares the selected engineer using the existing baseline', async () => {
    await mount({ kind: 'engineer', baseline: true })
    const compare = editor.actions.compare
    const selectEngineer = editor.selectEngineer
    await click('Сравнить с базовым')
    expect(selectEngineer).toHaveBeenCalledWith('E1')
    expect(compare).toHaveBeenCalledWith('base', 'p1')
  })

  it('opens the existing Day emergency form at the point without submitting an event', async () => {
    await mount({ workspace: 'day' })
    const setPicked = editor.view.simView.setPicked
    const setForm = editor.view.simView.setForm
    await click('Авария здесь')
    expect(setPicked).toHaveBeenCalledWith(point)
    expect(setForm).toHaveBeenCalledWith('urgent_order')
    expect(activeToolId()).toBe(SELECT_TOOL)
  })

  it('shows nearby orders and uses current engineer positions for straight-line distances', async () => {
    await act(async () => root.render(<MapPointDetails point={point} scenario={scenario} states={[{ engineerId: 'E1', position: point } as never]} onSelectOrder={vi.fn()} onSelectEngineer={vi.fn()} />))
    const links = [...host.querySelectorAll('button')].map((item) => item.textContent)
    expect(links[0]).toMatch(/^O1/)
    expect(links[2]).toBe('Анна Иванова · 0,00 км по прямой')
    expect(host.textContent).toContain('Район 1')
  })

  it.each([{ key: 'F10', shiftKey: true }, { key: 'ContextMenu', shiftKey: false }])('opens at the selected order with $key and restores focus on Escape', async (shortcut) => {
    await mount({ fullMap: true, selectedOrder: 'O1' })
    trigger.focus()
    const event = new KeyboardEvent('keydown', { ...shortcut, bubbles: true, cancelable: true })
    act(() => trigger.dispatchEvent(event))
    expect(event.defaultPrevented).toBe(true)
    expect(action('Открыть карточку')).not.toBeNull()
    act(() => document.activeElement!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true, cancelable: true })))
    expect(document.querySelector('[role="menu"]')).toBeNull()
    expect(document.activeElement).toBe(trigger)
  })

  it.each([true, false])('reports clipboard success=%s after a map right-click', async (success) => {
    const writeText = vi.fn(() => success ? Promise.resolve() : Promise.reject(new Error('Denied')))
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
    await mount({ fullMap: true })
    openPoint()
    await click('Копировать координаты')
    expect(writeText).toHaveBeenCalledOnce()
    expect(writeText.mock.calls[0][0]).toMatch(/^-?\d+\.\d{6}, -?\d+\.\d{6}$/)
    expect(host.querySelector('.mp-context-status')?.textContent).toContain(success ? 'Координаты скопированы' : 'Не удалось скопировать координаты')
  })

  it('opens a route menu and isolates its existing route geometry', async () => {
    await mount({ fullMap: true })
    const routes = host.querySelectorAll('.leaflet-overlay-pane path.leaflet-interactive')
    expect(routes).toHaveLength(2)
    act(() => routes[0].dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 100, clientY: 100 })))
    await click('Показать только этот маршрут')
    expect(host.querySelectorAll('.leaflet-overlay-pane path.leaflet-interactive')).toHaveLength(1)
    act(() => host.querySelector('.leaflet-overlay-pane path.leaflet-interactive')!.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, clientX: 100, clientY: 100 })))
    await click('Показать все маршруты')
    expect(host.querySelectorAll('.leaflet-overlay-pane path.leaflet-interactive')).toHaveLength(2)
  })
})
