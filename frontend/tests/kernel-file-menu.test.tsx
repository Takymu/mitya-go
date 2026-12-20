// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import App from '../src/App'
import * as client from '../src/kernel/client'
import * as files from '../src/file/project-files'
import { runCommand } from '../src/commands/registry'
import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { DataContext } from '../src/data/hooks'
import { createDataStore, type Transport } from '../src/data/store'
import { I18nProvider } from '../src/i18n/I18nProvider'
import { setLang } from '../src/i18n/i18n'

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

async function mountApp() {
  const base = fixtureTransport()
  const transport: Transport = fixtureTransport({
    query: async (name, args) => {
      if (name === 'kernel.plan') {
        const view = fixture('kernel.plan')
        return view as never
      }
      return base.query(name, args)
    },
  })
  const command = vi.spyOn(transport, 'command').mockImplementation(async (call) => ({ seq: 1, day_id: 'demo', plan_id: call.plan_id ?? null, version: 2, result: { saved_id: 'snapshot-1' } }))
  const store = createDataStore(transport)
  await act(async () => root.render(<I18nProvider><DataContext.Provider value={store}><App /></DataContext.Provider></I18nProvider>))
  for (let tick = 0; tick < 6; tick += 1) {
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)) })
  }
  return command
}

async function saveName(copy = false) {
  await press({ code: 'KeyS', ctrlKey: true, shiftKey: copy })
  const form = host.querySelector('form')!
  expect(form).not.toBeNull()
  await act(async () => form.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })))
}

describe('kernel file menu snapshots', () => {
  it.each([false, true])('saves the displayed kernel plan and version, copy=%s', async (copy) => {
    const command = await mountApp()
    await saveName(copy)
    expect(command).toHaveBeenCalledWith(expect.objectContaining({ name: 'kernel.save', day_id: 'demo', plan_id: 'p-0102', expected_version: 2, args: { name: expect.any(String) } }))
    expect(host.querySelector('form')).toBeNull()
    expect(vi.mocked(fetch).mock.calls.some(([input, init]) => String(input).startsWith('/api/saved') && init?.method === 'POST')).toBe(false)
    await press({ code: 'KeyS', ctrlKey: true })
    expect(command).toHaveBeenCalledTimes(2)
    expect(vi.mocked(fetch).mock.calls.some(([input, init]) => String(input).startsWith('/api/saved') && init?.method === 'DELETE')).toBe(false)
  })

  it('keeps the save form open when the snapshot fails', async () => {
    const command = await mountApp()
    command.mockRejectedValueOnce(new Error('save failed'))
    await saveName()
    expect(host.querySelector('form')).not.toBeNull()
    expect(host.querySelector('.fm-saved')?.textContent).toBe('')
  })
})

it('exports the displayed kernel plan through the report endpoint', async () => {
  const exported = vi.spyOn(client, 'exportPlanReport').mockResolvedValue('{"plan":"p-0102"}')
  const download = vi.spyOn(files, 'downloadText').mockImplementation(() => undefined)
  await mountApp()
  await act(async () => { expect(runCommand('file.export-json')).toBe(true) })
  expect(exported).toHaveBeenCalledWith('demo', 'p-0102', 'ru')
  expect(download).toHaveBeenCalledWith(expect.stringMatching(/\.json$/), '{"plan":"p-0102"}', 'application/json;charset=utf-8')
})
