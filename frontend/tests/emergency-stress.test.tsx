// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import { resolve } from 'node:path'
import { act, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { AnalysisView } from '../src/analysis/AnalysisView'
import { DataContext } from '../src/data/hooks'
import { fixture as kernelFixture, fixtureTransport } from '../src/data/fixture-transport'
import { createDataStore } from '../src/data/store'
import { kernelDisplay } from '../src/data/kernel-display'
import { setLang, setServerDictionaries } from '../src/i18n/i18n'
import { KernelError } from '../src/kernel/client'
import type { Kernel } from '../src/kernel/useKernel'
import { StressSection } from '../src/plugins/emergency-stress/StressSection'
import { EditorContext, type EditorContextValue } from '../src/shell/editor-context'
import { SlotContextProvider } from '../src/slots/Slot'
import type { SlotProps } from '../src/slots/types'
import fixture from './fixtures/emergency-stress-report.json'
import requestFixture from './fixtures/emergency-stress-request.json'

vi.mock('../src/analysis/compare/CompareFlow', () => ({ CompareFlow: () => <div /> }))

const PLUGIN_RU = JSON.parse(readFileSync(resolve(process.cwd(), '../backend/planner/plugins/emergency_stress/i18n/ru.json'), 'utf8')) as Record<string, string>
const PLAN_ID = 'kernel-plan-17'
const OTHER_PLAN_ID = 'kernel-plan-18'
const DAY_ID = 'kernel-day-17'
const PROPS: SlotProps = {
  dayId: DAY_ID,
  planId: PLAN_ID,
  planVersion: 2,
  selection: { orders: [], engineers: [] },
  at: null,
  workspace: 'analysis',
}
const SCENARIO = {
  orders: [
    { id: 'V-009', address: 'Город Москва, ул. Ленина, 1' },
    { id: 'V-045', address: 'Город Москва, ул. Мира, 2' },
    { id: 'V-047', address: 'Город Москва, ул. Гагарина, 3' },
  ],
}
const ACTOR = { kind: 'session', id: 'session', subject: null }

let root: Root | null = null
let host: HTMLElement | null = null
let focusOrder = vi.fn()
let report = structuredClone(fixture)
let operationState: 'running' | 'done' | 'failed' | 'cancelled' = 'running'
let operationMessage: { key: string; params: object } | null = null
let pollErrors = 0
let delayedStart: ((response: Response) => void) | null = null
let fetchMock: ReturnType<typeof vi.fn>

function answer(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

function operation() {
  return { id: 'op-stress', kind: 'emergency-stress.run', actor: ACTOR, state: operationState, progress: operationState === 'running' ? 0.5 : 1, message: operationMessage, result: null }
}

function editor(): EditorContextValue {
  return { view: { workspaceScenario: SCENARIO }, focusOrder } as unknown as EditorContextValue
}

function section(props: SlotProps = PROPS): ReactNode {
  return <EditorContext.Provider value={editor()}><StressSection {...props} /></EditorContext.Provider>
}

function mount(element: ReactNode): HTMLElement {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  act(() => root!.render(element))
  return host
}

async function flush(ms = 0) {
  await act(async () => { await new Promise((resolve) => setTimeout(resolve, ms)) })
}

function click(selector: string) {
  act(() => host!.querySelector<HTMLButtonElement>(selector)!.click())
}

function calls(path: string): RequestInit[] {
  return fetchMock.mock.calls.filter(([url]) => String(url).includes(path)).map(([, init]) => init as RequestInit)
}

beforeEach(() => {
  setLang('ru')
  setServerDictionaries({ ru: { 'emergency-stress': PLUGIN_RU, kernel: { 'budget.spent': 'Бюджет расчёта исчерпан', 'plan.missing': 'План не найден' } } })
  focusOrder = vi.fn()
  report = structuredClone(fixture)
  operationState = 'running'
  operationMessage = null
  pollErrors = 0
  delayedStart = null
  fetchMock = vi.fn(async (url: string, init?: RequestInit): Promise<Response> => {
    const body = init?.body ? JSON.parse(String(init.body)) as Record<string, string> : {}
    if (url.includes('/api/queries/emergency-stress.report') || url.includes('/api/operations/emergency-stress.run')) {
      if (body.day_id !== DAY_ID || (body.plan_id !== PLAN_ID && body.plan_id !== OTHER_PLAN_ID)) {
        return answer(404, { detail: { key: 'kernel.plan.missing', params: {} } })
      }
      if (url.includes('/queries/')) {
        return answer(200, { ...report, plan_id: body.plan_id, version: body.plan_id === OTHER_PLAN_ID ? 5 : 2 })
      }
      if (delayedStart !== null) {
        return new Promise((resolve) => { delayedStart = resolve })
      }
      return answer(200, operation())
    }
    if (url.endsWith('/api/operations/op-stress/cancel')) {
      operationState = 'cancelled'
      return answer(200, operation())
    }
    if (url.endsWith('/api/operations/op-stress')) {
      if (pollErrors > 0) {
        pollErrors -= 1
        throw new TypeError('connection lost')
      }
      return answer(200, operation())
    }
    return answer(404, { detail: { key: 'kernel.query.unknown', params: {} } })
  })
  vi.stubGlobal('fetch', fetchMock)
})

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
  setServerDictionaries({})
  vi.unstubAllGlobals()
})

describe('emergency stress section', () => {
  it('uses a kernel plan identity, starts collapsed, and explains the backend worst cell', async () => {
    const box = mount(section())
    await flush()
    expect(box.querySelector('.es-grid')).toBeNull()
    expect(calls('/queries/emergency-stress.report')).toHaveLength(1)
    click('.es-toggle')
    expect(box.querySelector('.es-worst')?.textContent).toContain('Худший момент 12:30: аварию не поставили')
    expect(box.querySelector('.es-worst')?.textContent).toContain('Выпало заявок: 1')
    expect(box.querySelector('.es-address')?.textContent).toBe('Москва, ул. Ленина, 1')
    expect(box.querySelector('.es-address')?.getAttribute('title')).toBe(SCENARIO.orders[0].address)
  })

  it('rejects legacy IDs and sends the exact request validated by the backend contract', async () => {
    vi.stubGlobal('crypto', { getRandomValues: (bytes: Uint8Array) => bytes.fill(0) })
    mount(section({ ...PROPS, planId: 'legacy-p1' }))
    await flush()
    expect(calls('/queries/emergency-stress.report')).toHaveLength(1)
    expect(host!.querySelector('.es-worst')).toBeNull()
    act(() => root!.render(section()))
    await flush()
    click('.es-head > button')
    await flush()
    expect(JSON.parse(String(calls('/operations/emergency-stress.run')[0].body))).toEqual(requestFixture)
    expect(host!.querySelector('.es-progress')).not.toBeNull()
  })

  it('labels failures and losses with address, moment, and result and selects the order', async () => {
    const box = mount(section())
    await flush()
    click('.es-toggle')
    const failed = box.querySelector<HTMLButtonElement>('.es-cell.failed')!
    expect(failed.getAttribute('aria-label')).toContain('Город Москва, ул. Гагарина, 3')
    expect(failed.getAttribute('aria-label')).toContain('10:30')
    expect(failed.getAttribute('aria-label')).toContain('Бюджет расчёта исчерпан')
    const lost = box.querySelector<HTMLButtonElement>('.es-cell.bad')!
    expect(lost.getAttribute('aria-label')).toContain('Выпало заявок: 2')
    act(() => lost.click())
    expect(focusOrder).toHaveBeenCalledWith('V-009')
  })

  it('keeps the report visibly stale when the same plan revision changes', async () => {
    const box = mount(section())
    await flush()
    click('.es-toggle')
    act(() => root!.render(section({ ...PROPS, planVersion: 3 })))
    expect(box.querySelector('.es-section')?.classList.contains('is-stale')).toBe(true)
    await flush()
    expect(calls('/queries/emergency-stress.report')).toHaveLength(2)
    expect(box.querySelector('.es-stale')?.textContent).toBe('План изменился после этого отчёта')
    expect(box.querySelector('.es-head > button')?.textContent).toBe('Пересчитать')
  })

  it('preserves progress and Cancel across a transient polling error, then resumes', async () => {
    pollErrors = 3
    const box = mount(section())
    await flush()
    click('.es-head > button')
    await flush()
    await flush(1650)
    expect(box.querySelector('.es-error')?.textContent).toContain('Нет связи')
    expect(box.querySelector('.es-progress')).not.toBeNull()
    expect(box.querySelector('.es-head > button')?.textContent).toBe('Остановить')
    operationState = 'done'
    await flush(550)
    expect(box.querySelector('.es-error')).toBeNull()
    expect(box.querySelector('.es-head > button')?.textContent).toBe('Пересчитать')
  })

  it('cancels a run when unmounted after a delayed start response', async () => {
    delayedStart = () => undefined
    mount(section())
    await flush()
    click('.es-head > button')
    await flush()
    const resolve = delayedStart!
    act(() => root!.unmount())
    await act(async () => { resolve(answer(200, operation())); await Promise.resolve() })
    await flush()
    expect(calls('/operations/op-stress/cancel')).toHaveLength(1)
    root = null
  })

  it('cancels a running operation on ordinary unmount', async () => {
    mount(section())
    await flush()
    click('.es-head > button')
    await flush()
    act(() => root!.unmount())
    await flush()
    expect(calls('/operations/op-stress/cancel')).toHaveLength(1)
    root = null
  })

  it('shows a report query error instead of an empty section', async () => {
    mount(section({ ...PROPS, planId: 'legacy-p1' }))
    await flush()
    expect(host!.querySelector('.es-error')?.textContent).toBe('План не найден')
  })

  it.each(['emergency-stress.busy', 'emergency-stress.not-selected'])('shows the kernel refusal %s', async (key) => {
    operationState = 'failed'
    operationMessage = { key, params: {} }
    const box = mount(section())
    await flush()
    click('.es-head > button')
    await flush()
    expect(box.querySelector('.es-error')?.textContent).toBe(PLUGIN_RU[key.replace('emergency-stress.', '')])
  })

  it('passes the selected comparison plan A and its kernel revision through AnalysisView', async () => {
    const currentView = kernelFixture('kernel.plan')
    currentView.day.id = DAY_ID
    currentView.plan = { ...currentView.plan!, id: PLAN_ID }
    const display = kernelDisplay(currentView, kernelFixture('kernel.paths'))!
    const otherPlan = { ...display.plan, id: OTHER_PLAN_ID }
    const matched = (plan: typeof display.plan) => ({ optimized: plan, baseline: null, scenario: display.scenario })
    const compareEditor = {
      ...editor(),
      plan: display.plan,
      review: null,
      variants: [],
      mine: null,
      sim: { events: [] },
      analysisPair: { a: OTHER_PLAN_ID, b: PLAN_ID },
      compared: { byId: { [PLAN_ID]: matched(display.plan), [OTHER_PLAN_ID]: matched(otherPlan) }, request: vi.fn() },
      map: { selectedOrder: null, selectOrder: vi.fn(), selectEngineer: vi.fn() },
      kernelDay: true,
      setAnalysisPair: vi.fn(),
    } as unknown as EditorContextValue
    const base = fixtureTransport()
    const query = vi.fn(async (name: string, args: Record<string, unknown>) => {
      if ('day_id' in args && args.day_id !== DAY_ID || 'plan_id' in args && args.plan_id !== PLAN_ID && args.plan_id !== OTHER_PLAN_ID) {
        throw new KernelError(404, { reasons: [{ key: 'kernel.plan.missing', params: {} }] })
      }
      if (name === 'kernel.plan') {
        return args.plan_id === OTHER_PLAN_ID
          ? { ...currentView, plan: { ...currentView.plan!, id: OTHER_PLAN_ID, version: 5 } }
          : currentView
      }
      return base.query(name, args)
    })
    const store = createDataStore({ ...base, query: query as typeof base.query })
    expect((await store.load('kernel.plan', { day_id: 'demo', plan_id: OTHER_PLAN_ID })).state).toBe('error')
    expect((await store.load('kernel.plan', { day_id: DAY_ID, plan_id: 'legacy-p1' })).state).toBe('error')
    const kernel = { plugins: [{ enabled: true, manifest: { id: 'emergency-stress', frontend: true } }] } as unknown as Kernel
    const plugins = [{ id: 'emergency-stress', slots: { analysis: StressSection } }]
    const renderAnalysis = (value: EditorContextValue) => (
      <DataContext.Provider value={store}>
        <EditorContext.Provider value={value}>
          <SlotContextProvider value={PROPS} kernel={kernel} plugins={plugins}>
            <AnalysisView />
          </SlotContextProvider>
        </EditorContext.Provider>
      </DataContext.Provider>
    )
    const box = mount(renderAnalysis(compareEditor))
    await flush()
    expect(query).toHaveBeenCalledWith('kernel.plan', { day_id: DAY_ID, plan_id: OTHER_PLAN_ID })
    expect(JSON.parse(String(calls('/queries/emergency-stress.report')[0].body))).toEqual({ day_id: DAY_ID, plan_id: OTHER_PLAN_ID })
    click('.es-toggle')
    expect(box.querySelector('.es-worst')?.textContent).toContain('Худший момент 12:30')
    click('.es-head > button')
    await flush()
    expect(JSON.parse(String(calls('/operations/emergency-stress.run')[0].body))).toMatchObject({ day_id: DAY_ID, plan_id: OTHER_PLAN_ID, expected_version: 5 })
    expect(box.querySelector('.es-progress')).not.toBeNull()
    act(() => root!.render(renderAnalysis({ ...compareEditor, kernelDay: false })))
    expect(box.querySelector('.es-section')).toBeNull()
  })
})
