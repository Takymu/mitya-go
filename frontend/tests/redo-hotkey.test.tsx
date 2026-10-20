// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import App from '../src/App'
import { runCommand } from '../src/commands/registry'
import { useUndoCommand } from '../src/commands/undo'
import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { DataContext } from '../src/data/hooks'
import { createDataStore, type Transport } from '../src/data/store'
import { I18nProvider } from '../src/i18n/I18nProvider'
import { setLang } from '../src/i18n/i18n'
import { NO_DAY_TAGS } from '../src/lists/use-day-tags'

vi.mock('../src/components/MapView', () => ({ MapView: () => null }))

let root: Root
let host: HTMLDivElement

function json(body: unknown, status = 200): Response {
  return { ok: status < 400, status, json: async () => body } as Response
}

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  setLang('ru')
  window.history.replaceState(null, '', '/?day=demo&plan=p-0102')
  HTMLElement.prototype.scrollIntoView = vi.fn()
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }))
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    if (url === '/api/scenarios' || url.startsWith('/api/saved') || url.startsWith('/api/plugins')) {
      return json([])
    }
    if (url.startsWith('/api/queries/kernel.day')) {
      return json(fixture('kernel.day'))
    }
    if (url.startsWith('/api/i18n/')) {
      return json({})
    }
    if (url.startsWith('/api/plans/current')) {
      return json(null)
    }
    return json({}, 404)
  }))
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
})

afterEach(async () => {
  await act(async () => root.unmount())
  host.remove()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

async function press(init: KeyboardEventInit, target: EventTarget = window) {
  let event!: KeyboardEvent
  await act(async () => {
    event = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init })
    target.dispatchEvent(event)
    await new Promise((resolve) => setTimeout(resolve, 0))
  })
  return event
}

async function mountApp(available: boolean) {
  const base = fixtureTransport()
  const transport: Transport = fixtureTransport({
    query: async (name, args) => {
      if (name === 'kernel.plan') {
        const view = fixture('kernel.plan')
        return { ...view, redo: available ? view.undo : null } as never
      }
      return base.query(name, args)
    },
  })
  const command = vi.spyOn(transport, 'command')
  const store = createDataStore(transport)
  await act(async () => root.render(<I18nProvider><DataContext.Provider value={store}><App /></DataContext.Provider></I18nProvider>))
  for (let tick = 0; tick < 6; tick += 1) {
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)) })
  }
  return command
}

async function redoItem() {
  await act(async () => host.querySelector<HTMLButtonElement>('.fm-box > button')!.click())
  await act(async () => [...host.querySelectorAll<HTMLButtonElement>('.fm-root > .fm-sub > button')].find((button) => button.textContent === 'Правка')!.click())
  return [...host.querySelectorAll<HTMLButtonElement>('[role=menu][aria-label="Правка"] button')].find((button) => button.textContent?.startsWith('Повторить'))!
}

describe('plan redo', () => {
  it('sends the kernel plan and current version through both existing hotkey aliases and Edit', async () => {
    const command = await mountApp(true)
    await press({ code: 'KeyY', key: 'н', ctrlKey: true })
    await press({ code: 'KeyZ', key: 'Я', ctrlKey: true, shiftKey: true })
    await press({ code: 'KeyZ', key: 'Z', metaKey: true, shiftKey: true })
    const item = await redoItem()
    expect(item.disabled).toBe(false)
    expect(item.textContent).toContain('Ctrl+Y / Ctrl+Shift+Z')
    await act(async () => item.click())
    expect(command).toHaveBeenCalledTimes(4)
    for (const [call] of command.mock.calls) {
      expect(call).toMatchObject({ name: 'kernel.redo', day_id: 'demo', plan_id: 'p-0102', expected_version: 2 })
    }
  })

  it('disables the menu and aliases when the kernel has no redo', async () => {
    const command = await mountApp(false)
    expect((await redoItem()).disabled).toBe(true)
    await press({ code: 'KeyY', ctrlKey: true })
    await press({ code: 'KeyZ', ctrlKey: true, shiftKey: true })
    expect(command).not.toHaveBeenCalled()
  })

  it('preserves text field redo even while a plan redo is available', async () => {
    const command = await mountApp(true)
    const input = document.createElement('input')
    host.append(input)
    expect((await press({ code: 'KeyY', ctrlKey: true }, input)).defaultPrevented).toBe(false)
    expect((await press({ code: 'KeyZ', ctrlKey: true, shiftKey: true }, input)).defaultPrevented).toBe(false)
    expect(command).not.toHaveBeenCalled()
  })

  it.each(['kernelReady', 'kernelOwned', 'kernelRedoAvailable'] as const)('requires %s before accepting redo', async (field) => {
    const redo = vi.fn(async () => undefined)
    function Harness() {
      useUndoCommand({ tags: NO_DAY_TAGS, routeUndo: async () => undefined, routeEnabled: true, busy: false, kernelOwned: true, kernelReady: true, kernelRedoAvailable: true, kernelRedo: redo, [field]: false })
      return null
    }
    await act(async () => root.render(<Harness />))
    expect(runCommand('plan.redo')).toBe(false)
    expect(redo).not.toHaveBeenCalled()
  })

  it.each(['busy', 'review'] as const)('blocks redo during %s', async (field) => {
    const redo = vi.fn(async () => undefined)
    function Harness() {
      useUndoCommand({ tags: NO_DAY_TAGS, routeUndo: async () => undefined, routeEnabled: false, busy: false, kernelOwned: true, kernelReady: true, kernelRedoAvailable: true, kernelRedo: redo, [field]: true })
      return null
    }
    await act(async () => root.render(<Harness />))
    expect(runCommand('plan.redo')).toBe(false)
    expect(redo).not.toHaveBeenCalled()
  })
})
