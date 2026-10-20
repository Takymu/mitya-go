// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { DataContext } from '../src/data/hooks'
import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { createDataStore, type QueryName } from '../src/data/store'
import { DayBar } from '../src/day/DayBar'
import { setDayMode } from '../src/day/day-mode'
import { setLang, tr } from '../src/i18n/i18n'
import type { DayView, FieldView } from '../src/kernel/types'
import type { Kernel } from '../src/kernel/useKernel'
import { EditorContext, type EditorContextValue } from '../src/shell/editor-context'
import { WorkspaceSwitcher, workspaceStatus } from '../src/shell/WorkspaceSwitcher'

vi.mock('../src/day/emergency-tool', () => ({ useEmergencyTool: () => false }))
vi.mock('../src/commands/registry', () => ({ useCommand: () => undefined }))

const kernel = {
  state: 'on',
  plugins: [
    { enabled: true, manifest: { id: 'field-http', provides: ['field-events'] } },
    { enabled: true, manifest: { id: 'engineer-link' } },
  ],
  enabled: () => true,
} as unknown as Kernel

let root: Root
let container: HTMLDivElement

beforeEach(() => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  setLang('ru')
  setDayMode('simulation')
  container = document.createElement('div')
  document.body.append(container)
  root = createRoot(container)
})

afterEach(async () => {
  await act(async () => root.unmount())
  container.remove()
  setDayMode('simulation')
  vi.clearAllMocks()
})

function radio(label: string): HTMLButtonElement {
  return [...container.querySelectorAll<HTMLButtonElement>('[role="radio"]')].find((button) => button.textContent === label)!
}

async function render(overrides: Partial<EditorContextValue> = {}, simOverrides: Record<string, unknown> = {}, dayOverrides: Partial<DayView> = {}, fieldOverrides: Partial<FieldView> = {}) {
  const transport = fixtureTransport({
    async query<T>(name: string) {
      const data = fixture(name as QueryName)
      return (name === 'kernel.day' ? { ...data as DayView, clock_s: 55_800, ...dayOverrides } : name === 'kernel.field' ? { ...data as FieldView, ...fieldOverrides } : data) as T
    },
  }, { days: ['day-kernel'] })
  const query = vi.spyOn(transport, 'query')
  const command = vi.spyOn(transport, 'command')
  const sim = {
    playing: false,
    busy: false,
    resumeIn: null,
    clock: 480,
    clockLabel: '08:00',
    range: [480, 1080],
    speed: 60,
    events: [],
    toggle: vi.fn(),
    pause: vi.fn(),
    reset: vi.fn(),
    setSpeed: vi.fn(),
    setClock: vi.fn(),
    ...simOverrides,
  }
  const editor = {
    kernel,
    kernelDay: true,
    kernelDayId: 'day-kernel',
    workspace: 'day',
    simTouched: true,
    plan: { metrics: { assigned: 1, orders_total: 2 } },
    review: null,
    actions: { planDay: vi.fn() },
    setDay: vi.fn(),
    setWorkspace: vi.fn(),
    dialogs: { openDialog: vi.fn() },
    panels: { left: { open: true }, right: { open: true }, toggle: vi.fn() },
    scenario: { engineers: [{ id: 'E01' }] },
    selectEngineer: vi.fn(),
    sim,
    ...overrides,
  } as unknown as EditorContextValue
  await act(async () => root.render(
    <DataContext.Provider value={createDataStore(transport)}>
      <EditorContext.Provider value={editor}>
        <WorkspaceSwitcher />
        <DayBar />
      </EditorContext.Provider>
    </DataContext.Provider>,
  ))
  return { sim, query, command }
}

describe('day mode entry', () => {
  it('opens the missing field source requirement by click and keyboard', async () => {
    await render({ kernel: { state: 'on', plugins: [], enabled: () => false } })

    expect(radio('Симуляция').getAttribute('aria-checked')).toBe('true')
    expect(radio('Реальный день').disabled).toBe(false)
    await act(async () => radio('Реальный день').click())
    expect(document.querySelector('[role="menu"]')?.textContent).toContain('Подключите источник данных с поля')
    await act(async () => document.querySelector('[role="menu"]')!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })))
    await act(async () => radio('Симуляция').dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true })))
    expect(radio('Симуляция').getAttribute('aria-checked')).toBe('true')
    expect(radio('Реальный день').getAttribute('aria-describedby')).toBe('day-mode-requirement')
    await act(async () => document.querySelector('[role="menu"]')!.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })))
    await act(async () => radio('Реальный день').dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true })))
    expect(document.activeElement).toBe(radio('Симуляция'))
  })

  it('does not offer execution for a legacy day', async () => {
    await render({ kernelDay: false, kernelDayId: null })

    expect(radio('Реальный день').disabled).toBe(false)
    await act(async () => radio('Реальный день').click())
    expect(document.querySelector('[role="menu"]')?.textContent).toContain('Примите план на этот день')
  })

  it('pauses playback and replaces simulation controls and workspace status with field data and the kernel clock', async () => {
    const { sim, query, command } = await render({}, { playing: true })
    await act(async () => radio('Реальный день').click())

    expect(sim.pause).toHaveBeenCalledOnce()
    expect(command).toHaveBeenCalledWith({ name: 'kernel.clock', day_id: 'day-kernel', args: { at_s: 28800, running: true } })
    expect(radio('Реальный день').getAttribute('aria-checked')).toBe('true')
    expect(container.querySelector('[aria-label="Часы дня"]')?.textContent).toBe('15:30')
    expect(container.textContent).toContain('Часы дня')
    expect(container.textContent).toContain('Данные с поля')
    expect(container.querySelector('[aria-label="Время дня"]')).toBeNull()
    expect(container.querySelector('[aria-current="page"] .sh-ws-status')?.textContent).toBe('Реальный день')
    expect(query).toHaveBeenCalledWith('kernel.day', { day_id: 'day-kernel', at_s: null })
    expect(query).toHaveBeenCalledWith('kernel.field', { day_id: 'day-kernel' })

    await act(async () => radio('Реальный день').dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowLeft', bubbles: true })))
    expect(radio('Симуляция').getAttribute('aria-checked')).toBe('true')
    expect(document.activeElement).toBe(radio('Симуляция'))
    expect(container.querySelector('[aria-label="Время дня"]')).not.toBeNull()
  })

  it('opens planning when the day has no selected plan', async () => {
    const setWorkspace = vi.fn()
    await render({ setWorkspace }, {}, { plan: null })
    await act(async () => radio('Реальный день').click())
    expect(document.querySelector('[role="menu"]')?.textContent).toContain('Примите план на этот день')
    await act(async () => document.querySelector<HTMLButtonElement>('[role="menuitem"]')!.click())
    expect(setWorkspace).toHaveBeenCalledWith('planning')
    expect(radio('Симуляция').getAttribute('aria-checked')).toBe('true')
  })

  it('opens settings for the missing engineer app', async () => {
    const openDialog = vi.fn()
    await render({ kernel: { ...kernel, plugins: kernel.plugins.slice(0, 1) }, dialogs: { openDialog } as EditorContextValue['dialogs'] })
    await act(async () => radio('Реальный день').click())
    expect(document.querySelector('[role="menu"]')?.textContent).toContain('Включите приложение инженера')
    await act(async () => document.querySelector<HTMLButtonElement>('[role="menuitem"]')!.click())
    expect(openDialog).toHaveBeenCalledWith('settings')
  })

  it('opens real day without marks and directs link issuance to the engineer inspector', async () => {
    const selectEngineer = vi.fn()
    const toggle = vi.fn()
    await render({ selectEngineer, panels: { left: { open: true }, right: { open: false }, toggle } as unknown as EditorContextValue['panels'] }, {}, {}, { engineers: {} })
    await act(async () => radio('Реальный день').click())
    expect(radio('Реальный день').getAttribute('aria-checked')).toBe('true')
    const issue = [...container.querySelectorAll<HTMLButtonElement>('button')].find((button) => button.textContent === 'Выдайте ссылку инженеру')!
    await act(async () => issue.click())
    expect(selectEngineer).toHaveBeenCalledWith('E01')
    expect(toggle).toHaveBeenCalledWith('right')
  })

  it('does not prompt for a link when an engineer has reported status without GPS', async () => {
    await render({}, {}, {}, { engineers: { E01: { engineer_id: 'E01', marks: [], last_mark_s: null, status: { status: 'started', order_id: 'one', t_s: 55_000 } } } })
    await act(async () => radio('Реальный день').click())
    expect(container.textContent).not.toContain('Выдайте ссылку инженеру')
  })

  it('clears an automatic resume countdown before entering real day', async () => {
    const { sim } = await render({}, { resumeIn: 3 })
    await act(async () => radio('Реальный день').click())

    expect(sim.pause).toHaveBeenCalledOnce()
    expect(sim.toggle).not.toHaveBeenCalled()
  })

  it('waits for a running simulation event so it cannot resume after switching', async () => {
    const { sim } = await render({}, { busy: true })
    expect(radio('Реальный день').disabled).toBe(false)
    await act(async () => radio('Реальный день').click())
    expect(sim.toggle).not.toHaveBeenCalled()
    expect(document.querySelector('[role="menu"]')?.textContent).toContain('Дождитесь завершения перестроения плана')
    expect(radio('Симуляция').getAttribute('aria-checked')).toBe('true')
  })
})


describe('day workspace status', () => {
  it.each([
    [600, false, false, '10:00 · не начат'],
    [612, true, true, '10:12 · идёт'],
    [612, false, true, '10:12 · пауза'],
    [1080, false, true, 'завершён'],
  ])('shows day state at %s', async (clock, playing, simTouched, label) => {
    await render({ simTouched }, { clock, playing })
    expect(container.querySelector('[aria-current="page"] .sh-ws-status')?.textContent).toBe(label)
  })

  it('keeps the completion state when playback reaches the end', () => {
    const editor = { plan: null, review: null, simTouched: true, sim: { clock: 1080, range: [600, 1080], playing: true } } as unknown as EditorContextValue
    expect(workspaceStatus('day', editor, tr).text).toBe('завершён')
  })
})


describe('compact day controls', () => {
  it('keeps playback and reset icon-only, with labels and actions', async () => {
    const planDay = vi.fn()
    const { sim, command } = await render({ actions: { planDay } as EditorContextValue['actions'] })
    const play = container.querySelector<HTMLButtonElement>('.play')!
    const reset = container.querySelector<HTMLButtonElement>('.restart')!
    expect(play.textContent).toBe('')
    expect(play.getAttribute('aria-label')).toBe('Пуск')
    expect(play.title).toBe('Пуск')
    expect(play.querySelector('.lucide-play')).not.toBeNull()
    expect(reset.textContent).toBe('')
    expect(reset.getAttribute('aria-label')).toBe('Начать день заново')
    expect(reset.querySelector('.lucide-rotate-ccw')).not.toBeNull()
    await act(async () => play.click())
    await act(async () => reset.click())
    expect(sim.toggle).toHaveBeenCalledOnce()
    expect(planDay).not.toHaveBeenCalled()
    expect(command).toHaveBeenCalledWith({ name: 'kernel.restart', day_id: 'day-kernel' })
    expect(command).toHaveBeenCalledWith({ name: 'kernel.clock', day_id: 'day-kernel', args: { at_s: 0 } })
    expect(sim.reset).toHaveBeenCalledWith([], 480, [])
    await render({}, { playing: true })
    expect(container.querySelector('.play')?.getAttribute('aria-label')).toBe('Пауза')
    expect(container.querySelector('.lucide-pause')).not.toBeNull()
  })

  it('shows Planning-style hour labels, event ticks and keyboard speed controls', async () => {
    const { sim } = await render({}, { events: [{ id: 'event-1', status: 'pending', event: { type: 'cancel_order', time: '10:00', order_id: 'one' } }] })
    expect([...container.querySelectorAll('.scrub-hours span')].map((span) => span.textContent)).toEqual(['08:00', '10:00', '12:00', '14:00', '16:00', '18:00'])
    expect(container.querySelector<HTMLElement>('.scrub-ticks .tick')?.style.left).toBe('20%')
    expect(container.querySelector('[aria-label="Время дня"]')?.getAttribute('aria-valuetext')).toBe('08:00')
    const speed = container.querySelector<HTMLButtonElement>('.sim-speeds [aria-checked="true"]')!
    expect(speed.textContent).toBe('×60')
    expect(speed.tabIndex).toBe(0)
    await act(async () => speed.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true })))
    expect(sim.setSpeed).toHaveBeenCalledWith(120)
  })
})
