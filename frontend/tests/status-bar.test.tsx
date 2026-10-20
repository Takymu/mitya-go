// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { fixtureTransport } from '../src/data/fixture-transport'
import { forgetCompute, lastCompute, rememberCompute, useLastCompute } from '../src/data/last-compute'
import { createDataStore, type Transport } from '../src/data/store'
import type { Compute } from '../src/data/useCompute'
import { COMPUTE, useCompute } from '../src/data/useCompute'
import type { Committed, Message, Operation } from '../src/kernel/types'
import { setServerDictionaries } from '../src/i18n/i18n'
import { I18nProvider } from '../src/i18n/I18nProvider'
import { EditorContext, type EditorContextValue } from '../src/shell/editor-context'
import { StatusBar, finishedCompute } from '../src/shell/StatusBar'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
import { render } from './data/render'

const PARAMS = { day_id: 'demo', plan_id: 'p-0102', args: {} }
const SEARCH: Message = { key: 'kernel.search.limited', params: { seconds: 2 } }
const ACTOR = { kind: 'session', id: 's1', subject: null }
const COMMITTED: Committed = { seq: 1, day_id: 'demo', plan_id: 'p-0102', version: 2, result: {} }
const SERVER = { ru: { kernel: { 'search.limited': 'Поиск остановлен по пределу времени {seconds} с' } } }
let root: Root | null = null
let host: HTMLElement | null = null

function editorWith(workspace: 'planning' | 'day', compute: Compute): EditorContextValue {
  return {
    workspace,
    setWorkspace: () => undefined,
    job: null,
    uploading: null,
    plan: null,
    scenario: null,
    sim: { events: [] },
    compute,
  } as unknown as EditorContextValue
}

function computeStatus(compute: Partial<Compute>): Compute {
  return { state: 'idle', progress: null, message: null, planId: null, start: async () => undefined, cancel: async () => undefined, ...compute }
}

async function draw(workspace: 'planning' | 'day', compute: Compute) {
  host ??= document.createElement('div')
  if (!host.isConnected) {
    document.body.append(host)
  }
  root ??= createRoot(host)
  await act(async () => {
    root!.render(
      <I18nProvider server={SERVER}>
        <EditorContext.Provider value={editorWith(workspace, compute)}>
          <StatusBar />
        </EditorContext.Provider>
      </I18nProvider>,
    )
  })
  return host
}

function operation(state: Operation['state'], message: Message | null): Operation {
  return { id: 'op-1', kind: COMPUTE, actor: ACTOR, state, progress: state === 'running' ? 0.3 : 1, message, result: state === 'done' ? JSON.stringify(COMMITTED) : null }
}

beforeEach(() => {
  vi.useFakeTimers()
  forgetCompute()
  setServerDictionaries(SERVER)
})

afterEach(async () => {
  await act(async () => root?.unmount())
  host?.remove()
  root = null
  host = null
  setServerDictionaries({ ru: {}, en: {} })
  vi.useRealTimers()
  vi.restoreAllMocks()
})

describe('last compute message', () => {
  it('keeps the message of the finished calculation until the next one starts', async () => {
    let calls = 0
    const transport = fixtureTransport({
      startOperation: async () => {
        calls += 1
        return calls === 1 ? operation('done', SEARCH) : operation('running', null)
      },
    } satisfies Partial<Transport>)
    const store = createDataStore(transport)

    await render(store, () => useCompute(PARAMS)).start()
    await vi.advanceTimersByTimeAsync(0)

    expect(render(store, useLastCompute)).toMatchObject({ state: 'done', message: SEARCH })
    expect(finishedCompute(lastCompute())).toMatchObject({ state: 'done', message: SEARCH })

    await render(store, () => useCompute(PARAMS)).start()

    expect(lastCompute()).toMatchObject({ state: 'running', message: null })
    expect(render(store, useLastCompute)).toMatchObject({ state: 'running', message: null })
    expect(finishedCompute(lastCompute())).toBeNull()
  })

  it('shows a finished line only for a finished calculation with a message', () => {
    expect(finishedCompute(null)).toBeNull()
    expect(finishedCompute({ state: 'idle', progress: null, message: null, planId: null })).toBeNull()
    expect(finishedCompute({ state: 'running', progress: 0.4, message: SEARCH, planId: null })).toBeNull()
    expect(finishedCompute({ state: 'cancelled', progress: null, message: { key: 'kernel.cancelled', params: {} }, planId: null })).not.toBeNull()
    expect(finishedCompute({ state: 'done', progress: 1, message: null, planId: 'p-0102' })).toMatchObject({ message: { key: 'ui.shell.run.ready' } })
  })

  it('replaces the raw operation message with a localized ready line', () => {
    const done: Message = { key: 'kernel.operation.done', params: { kind: COMPUTE } }

    expect(finishedCompute({ state: 'done', progress: 1, message: done, planId: 'p-0102' })).toMatchObject({ message: { key: 'ui.shell.run.ready' } })
  })
})

describe('the status line of a kernel compute', () => {
  it('cancels the displayed factors calculation instead of the main planning session', async () => {
    const transport = fixtureTransport({
      startOperation: async () => operation('running', null),
      operation: async () => operation('cancelled', null),
    })
    const cancelFactors = vi.spyOn(transport, 'cancelOperation')
    const store = createDataStore(transport)
    const main = render(store, () => useCompute(PARAMS))
    const cancelMain = vi.fn(main.cancel)
    await render(store, () => useCompute({ ...PARAMS, args: { factors: true } })).start()
    const line = await draw('planning', { ...main, cancel: cancelMain })

    await act(async () => line.querySelector<HTMLButtonElement>('.sh-run-stop')!.click())

    expect(cancelFactors).toHaveBeenCalledWith('op-1', undefined)
    expect(cancelMain).not.toHaveBeenCalled()
  })

  it('shows the active variant, determinate percent and remaining seconds with a labelled cancel icon', async () => {
    const compute = computeStatus({
      state: 'running', progress: 0.6,
      message: { key: 'kernel.compute.progress', params: { remaining_s: 12 } },
      variants: { variant_total: 3, variant_index: 2, variant_label: 'Меньший пробег', previews: [] },
    })
    act(() => rememberCompute(compute))
    const line = await draw('planning', compute)
    expect(line.textContent).toContain('Меньший пробег, 2 из 3')
    expect(line.textContent).toContain('60 %')
    expect(line.textContent).toContain('~12 с')
    expect(line.querySelector('[role="progressbar"]')?.getAttribute('aria-valuenow')).toBe('60')
    const cancel = line.querySelector<HTMLButtonElement>('.sh-run-stop')!
    expect(cancel.title).toBe(cancel.getAttribute('aria-label'))
    expect(cancel.querySelector('svg')?.getAttribute('aria-hidden')).toBe('true')
  })

  it('shows a localized ready line instead of the operation message after a successful compute', async () => {
    const done: Message = { key: 'kernel.operation.done', params: { kind: COMPUTE } }
    act(() => rememberCompute({ state: 'done', progress: 1, message: done, planId: 'p-0102', dayId: 'demo' }))

    const text = (await draw('planning', computeStatus({ state: 'done', message: done, planId: 'p-0102' }))).textContent

    expect(text).toContain('План готов')
    expect(text).not.toContain('Операция')
  })

  it('keeps the final message across workspace switches until the next compute starts', async () => {
    act(() => rememberCompute({ state: 'done', progress: 1, message: SEARCH, planId: 'p-0102', dayId: 'demo' }))
    const cancel = vi.fn(async () => undefined)

    expect((await draw('planning', computeStatus({ state: 'done', message: SEARCH, planId: 'p-0102', cancel }))).textContent).toContain('Поиск остановлен по пределу времени 2 с')
    expect((await draw('day', computeStatus({ state: 'done', message: SEARCH, planId: 'p-0102', cancel }))).textContent).toContain('Поиск остановлен по пределу времени 2 с')

    act(() => rememberCompute({ state: 'running', progress: 0.4, message: null, planId: null, dayId: 'demo' }, cancel))
    const running = await draw('planning', computeStatus({ state: 'running', progress: 0.4, cancel }))
    expect(running.textContent).toContain('Идёт расчёт')
    expect(running.textContent).toContain('40 %')
    expect(running.textContent).not.toContain('Поиск остановлен')

    await act(async () => {
      running.querySelector<HTMLButtonElement>('.sh-run-stop')!.click()
    })
    expect(cancel).toHaveBeenCalledTimes(1)
  })
})
