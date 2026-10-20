// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { DataContext } from '../src/data/hooks'
import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { createDataStore, type QueryName } from '../src/data/store'
import { DayBar } from '../src/day/DayBar'
import { setDayMode } from '../src/day/day-mode'
import { setLang } from '../src/i18n/i18n'
import type { DayView } from '../src/kernel/types'
import type { Kernel } from '../src/kernel/useKernel'
import { EditorContext, type EditorContextValue } from '../src/shell/editor-context'
import { WorkspaceSwitcher } from '../src/shell/WorkspaceSwitcher'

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

async function render(overrides: Partial<EditorContextValue> = {}, simOverrides: Record<string, unknown> = {}) {
  const transport = fixtureTransport({
    async query<T>(name: string) {
      const data = fixture(name as QueryName)
      return (name === 'kernel.day' ? { ...data as DayView, clock_s: 55_800 } : data) as T
    },
  })
  const query = vi.spyOn(transport, 'query')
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
  return { sim, query }
}

describe('day mode entry', () => {
  it('keeps real day discoverable when field plugins are missing, without entering it by keyboard', async () => {
    await render({ kernel: { state: 'on', plugins: [], enabled: () => false } })

    expect(radio('Симуляция').getAttribute('aria-checked')).toBe('true')
    expect(radio('Реальный день').disabled).toBe(true)
    expect(radio('Реальный день').title).toBe('Данные с поля недоступны')
    await act(async () => radio('Симуляция').dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true })))
    expect(radio('Симуляция').getAttribute('aria-checked')).toBe('true')
    expect(document.activeElement).toBe(radio('Симуляция'))
  })

  it('does not offer execution for a legacy day', async () => {
    await render({ kernelDay: false, kernelDayId: null })

    expect(radio('Реальный день').disabled).toBe(true)
  })

  it('pauses playback and replaces simulation controls and workspace status with field data and the kernel clock', async () => {
    const { sim, query } = await render({}, { playing: true })
    await act(async () => radio('Реальный день').click())

    expect(sim.toggle).toHaveBeenCalledOnce()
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

  it('clears an automatic resume countdown before entering real day', async () => {
    const { sim } = await render({}, { resumeIn: 3 })
    await act(async () => radio('Реальный день').click())

    expect(sim.setClock).toHaveBeenCalledWith(480)
    expect(sim.toggle).not.toHaveBeenCalled()
  })

  it('waits for a running simulation event so it cannot resume after switching', async () => {
    const { sim } = await render({}, { busy: true })
    expect(radio('Реальный день').disabled).toBe(true)
    expect(radio('Реальный день').title).toBe('Перестраиваем план')
    await act(async () => radio('Реальный день').click())
    expect(sim.toggle).not.toHaveBeenCalled()
    expect(radio('Симуляция').getAttribute('aria-checked')).toBe('true')
  })
})
