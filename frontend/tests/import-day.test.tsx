// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { api, streamJob } from '../src/api'
import { DataContext } from '../src/data/hooks'
import type { DataStore } from '../src/data/store'
import { useScenarioCatalog } from '../src/useScenarioCatalog'

vi.mock('../src/api', () => ({
  api: { scenarios: vi.fn(), uploadJob: vi.fn(), cancelJob: vi.fn() },
  streamJob: vi.fn(),
}))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const onError = vi.fn()
const store = { invalidate: vi.fn(), load: vi.fn() } as unknown as DataStore
let root: Root
let host: HTMLElement
let catalog: ReturnType<typeof useScenarioCatalog>

function response(status: number, body: unknown): Response {
  return { ok: status < 400, status, json: async () => body } as Response
}

function Probe() {
  catalog = useScenarioCatalog(onError)
  return <output>{catalog.scenarioId}</output>
}

beforeEach(async () => {
  localStorage.clear()
  vi.clearAllMocks()
  vi.mocked(api.scenarios).mockResolvedValue([])
  vi.mocked(store.load).mockResolvedValue({ state: 'ready', data: null, error: null })
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => root.render(<DataContext.Provider value={store}><Probe /></DataContext.Provider>))
})

afterEach(async () => {
  await act(async () => root.unmount())
  host.remove()
  vi.unstubAllGlobals()
})

it('imports JSON through the kernel, refreshes the tree, and opens the created day', async () => {
  const fetch = vi.fn().mockResolvedValue(response(200, {
    id: 'op-1', state: 'done', progress: 1, message: null,
    result: JSON.stringify({ day_id: 'kernel-day', plan_id: null }),
  }))
  vi.stubGlobal('fetch', fetch)

  await act(async () => catalog.upload(new File(['{}'], 'day.json', { type: 'application/json' })))

  expect(fetch).toHaveBeenCalledOnce()
  expect(fetch.mock.calls[0][0]).toBe('/api/imports/data-beeline.scenario-json')
  expect(fetch.mock.calls[0][1].body.get('files').name).toBe('day.json')
  expect(fetch.mock.calls[0][1].headers['X-Session']).toBeTruthy()
  expect(store.invalidate).toHaveBeenCalledOnce()
  expect(store.load).toHaveBeenCalledWith('kernel.tree', {})
  expect(host.textContent).toBe('kernel-day')
  expect(api.uploadJob).not.toHaveBeenCalled()
})

it('uses the legacy upload only after the kernel refuses the file and shows the reason', async () => {
  const fetch = vi.fn().mockResolvedValue(response(200, {
    id: 'op-2', state: 'failed', progress: null,
    message: { key: 'data-beeline.import.bad-csv', params: { file: 'day.csv' } }, result: null,
  }))
  vi.stubGlobal('fetch', fetch)
  vi.mocked(api.uploadJob).mockResolvedValue({ job_id: 'legacy-1' })
  vi.mocked(streamJob).mockResolvedValue({ id: 'legacy-day' })

  await act(async () => catalog.upload(new File(['bad'], 'day.csv')))

  expect(api.uploadJob).toHaveBeenCalledOnce()
  expect(fetch.mock.calls[0][0]).toBe('/api/imports/data-beeline.beeline-csv')
  expect(host.textContent).toBe('legacy-day')
  expect(onError).toHaveBeenLastCalledWith(expect.stringContaining('Сервис планирования не выполнил запрос'))
  expect(store.invalidate).not.toHaveBeenCalled()
})

it('does not fall back when the kernel cannot be reached', async () => {
  vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError('offline')))

  await act(async () => catalog.upload(new File(['a'], 'day.csv')))

  expect(api.uploadJob).not.toHaveBeenCalled()
  expect(onError).toHaveBeenLastCalledWith(expect.stringContaining('Файл не загружен'))
})

it('cancels an active kernel operation from the shared upload control', async () => {
  const running = { id: 'op-3', state: 'running', progress: 0.4, message: null, result: null }
  const fetch = vi.fn(async (url: string) => response(200, url.endsWith('/cancel') ? { ...running, state: 'cancelled' } : running))
  vi.stubGlobal('fetch', fetch)

  let pending!: Promise<void>
  await act(async () => {
    pending = catalog.upload(new File(['a'], 'day.csv'))
    await new Promise((resolve) => window.setTimeout(resolve, 0))
  })
  expect(catalog.uploadProgress).toEqual({ stage: 'kernel', done: 40, total: 100 })
  await act(async () => {
    catalog.cancelUpload()
    await pending
  })

  expect(fetch.mock.calls.map(([url]) => url)).toContain('/api/operations/op-3/cancel')
  expect(catalog.uploading).toBe(false)
  expect(api.uploadJob).not.toHaveBeenCalled()
})

it('shows polled kernel progress before opening the completed day', async () => {
  const running = { id: 'op-4', state: 'running', progress: 0.35, message: null, result: null }
  const done = { ...running, state: 'done', progress: 1, result: JSON.stringify({ day_id: 'polled-day' }) }
  const fetch = vi.fn()
    .mockResolvedValueOnce(response(200, running))
    .mockResolvedValueOnce(response(200, done))
  vi.stubGlobal('fetch', fetch)

  let pending!: Promise<void>
  await act(async () => {
    pending = catalog.upload(new File(['{}'], 'day.json'))
    await new Promise((resolve) => window.setTimeout(resolve, 0))
  })
  expect(catalog.uploadProgress).toEqual({ stage: 'kernel', done: 35, total: 100 })
  await act(async () => pending)

  expect(fetch.mock.calls.map(([url]) => url)).toEqual([
    '/api/imports/data-beeline.scenario-json',
    '/api/operations/op-4',
  ])
  expect(host.textContent).toBe('polled-day')
})
