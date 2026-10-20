// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { DEFAULT_PARAMS } from '../src/components/PlanControl'
import { kernelComputeArgs } from '../src/data/useKernelPlanning'
import { setLang, setServerDictionaries } from '../src/i18n/i18n'
import settingsView from '../src/kernel/fixtures/settings-view.json'
import type { PluginStatus, SettingsView } from '../src/kernel/types'
import { PlanSettingsDialog } from '../src/settings/PlanSettingsDialog'
import type { EditorContextValue } from '../src/shell/editor-context'
import pluginsFixture from './fixtures/kernel/plugins.json'
import { folderPreset, setFolderPreset } from '../src/tree/folders'
import { PRESETS_STORAGE, selectedPlanPresets } from '../src/settings/plan-presets'
import { tr } from '../src/i18n/i18n'

const mocks = vi.hoisted(() => ({ editor: {} as EditorContextValue, view: {} as SettingsView }))
vi.mock('../src/shell/editor-context', () => ({ useEditor: () => mocks.editor }))
vi.mock('../src/data/hooks', () => ({ useSettingsView: () => ({ data: mocks.view }) }))
vi.mock('../src/slots/registry', () => ({ PLUGINS: [] }))

let root: Root
let host: HTMLDivElement

async function search(query: string) {
  const input = host.querySelector<HTMLInputElement>('input[type="search"]')!
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, query)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

async function click(text: string) {
  const button = Array.from(host.querySelectorAll('button')).find((item) => item.textContent?.trim() === text)!
  await act(async () => button.click())
}

beforeEach(async () => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  HTMLDialogElement.prototype.showModal = function () { this.open = true }
  HTMLDialogElement.prototype.close = function () { this.open = false }
  localStorage.clear()
  setLang('ru')
  setServerDictionaries({ ru: { 'lunch-break': { title: 'Обед', description: 'Перерыв в смене', 'settings.duration_min': 'Длительность перерыва', 'settings.duration_min.description': 'Время отдыха инженера' } } })
  const lunch = pluginsFixture.find((status) => status.manifest.id === 'lunch-break') as unknown as PluginStatus
  mocks.view = { ...settingsView, params: { plugins: ['lunch-break'], settings: settingsView.params.settings }, required: [] } as unknown as SettingsView
  mocks.editor = {
    dialogs: { open: { name: 'plan-settings', arg: { oneOff: true } }, close: vi.fn() },
    days: [{ id: 'demo', engineers: 12 }], dayId: 'demo',
    params: { ...DEFAULT_PARAMS }, setParams: vi.fn(), plan: null,
    simTouched: false, busy: false, kernelDay: true,
    kernel: { state: 'on', plugins: [lunch] }, actions: { planDay: vi.fn() },
  } as unknown as EditorContextValue
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => root.render(<PlanSettingsDialog />))
})

afterEach(async () => {
  await act(async () => root.unmount())
  host.remove()
  setServerDictionaries({})
})

describe('E1 plan settings', () => {
  it('runs one plan without replacing the saved folder settings', async () => {
    const original = { params: { ...DEFAULT_PARAMS, timeLimit: 12 } }
    setFolderPreset('zone:east', original)
    mocks.editor.dialogs.open = { name: 'plan-settings', arg: { folder: 'zone:east', oneOff: true } }
    await act(async () => { root.unmount() })
    root = createRoot(host)
    await act(async () => root.render(<PlanSettingsDialog />))
    await click('Спланировать с этими настройками')
    const used = vi.mocked(mocks.editor.actions.planDay).mock.calls[0][0]
    expect(used?.params.objective).toBe('min_engineers')
    expect(used?.variants).toHaveLength(1)
    const args = kernelComputeArgs(used!.params, used!.variant ?? null, used!.variants) as {
      variants: { name: string; plugins: string[]; variants?: unknown }[]
    }
    expect(args.variants).toHaveLength(1)
    expect(args.variants[0].name).toBe('')
    expect(args.variants[0].plugins).toContain('fleet-size')
    expect(args.variants[0].plugins).not.toContain('reserve-pool')
    expect(args.variants[0]).not.toHaveProperty('variants')
    expect(folderPreset('zone:east')).toEqual(original)
  })

  it('starts with all four presets and remembers the checked presets after reopening', async () => {
    mocks.editor.dialogs.open = { name: 'plan-settings' }
    await act(async () => root.unmount())
    root = createRoot(host)
    await act(async () => root.render(<PlanSettingsDialog />))
    const checks = () => [...host.querySelectorAll<HTMLInputElement>('.st-presets input')]
    expect(checks()).toHaveLength(4)
    expect(checks().every((input) => input.checked)).toBe(true)
    await act(async () => checks()[1].click())
    expect(JSON.parse(localStorage.getItem(PRESETS_STORAGE)!)).toEqual(['min_engineers', 'balanced', 'rating_priority'])
    await act(async () => root.unmount())
    root = createRoot(host)
    await act(async () => root.render(<PlanSettingsDialog />))
    expect(checks().map((input) => input.checked)).toEqual([true, false, true, true])
    const request = selectedPlanPresets(tr)
    expect(request.variants?.map((preset) => preset.name)).toEqual(['Меньше инженеров', 'Ровная загрузка', 'Приоритет рейтинга'])
    await act(async () => checks()[2].click())
    await act(async () => checks()[3].click())
    expect(checks()[0].disabled).toBe(true)
    await click('Сгенерировать планы')
    expect(mocks.editor.actions.planDay).toHaveBeenCalledWith(expect.objectContaining({
      variants: [expect.objectContaining({ name: 'Меньше инженеров', params: expect.objectContaining({ objective: 'min_engineers' }) })],
    }))
  })

  it('collapses sections and reveals only individual matching settings by translated name or description', async () => {
    await click('Расчёт')
    const calculation = host.querySelector<HTMLButtonElement>('button[aria-controls="st-plan-calc-panel"]')!
    expect(calculation.getAttribute('aria-expanded')).toBe('false')
    expect(host.querySelector('#st-plan-calc-panel')?.hasAttribute('hidden')).toBe(true)

    await search('время отдыха')
    expect(host.textContent).toContain('Длительность перерыва')
    expect(host.textContent).not.toContain('Зерно поиска')
    expect(host.textContent).not.toContain('Earliest')
    expect(host.querySelectorAll('.st-field')).toHaveLength(1)

    await search('  ЗЕРНО  ')
    expect(host.textContent).toContain('Зерно поиска')
    expect(host.querySelectorAll('.st-field')).toHaveLength(1)
    expect(host.textContent).not.toContain('Длительность перерыва')

    await search('неизвестная настройка')
    expect(host.querySelector('[role="status"]')?.textContent).toContain('Настройки не найдены')
    await search('')
    expect(calculation.getAttribute('aria-expanded')).toBe('false')
    expect(host.textContent).toContain('Время на поиск, с')
  })

  it('keeps hidden invalid drafts and submits the full settings after reset', async () => {
    await search('Зерно')
    const input = host.querySelector<HTMLInputElement>('input[type="number"]')!
    await act(async () => {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, '-1')
      input.dispatchEvent(new Event('input', { bubbles: true }))
    })
    await search('обед')
    const run = Array.from(host.querySelectorAll('button')).find((item) => item.textContent === 'Спланировать с этими настройками')!
    expect(run.disabled).toBe(true)
    await click('Сбросить к умолчанию')
    expect(run.disabled).toBe(false)
    await click('Спланировать с этими настройками')
    expect(mocks.editor.actions.planDay).toHaveBeenCalledWith(expect.objectContaining({
      params: { ...DEFAULT_PARAMS, objective: 'min_engineers' },
      variant: expect.objectContaining({ settings: expect.objectContaining({ kernel: expect.objectContaining({ seed: 42, time_limit_s: 20 }) }) }),
    }))
  })
})
