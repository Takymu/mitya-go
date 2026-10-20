import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import {
  cancelOperation,
  command,
  dictionaries,
  KernelError,
  notifications,
  operation,
  plugins,
  query,
  requestId,
  startOperation,
} from '../src/kernel/client'
import type { Committed } from '../src/kernel/types'
import { loadKernel } from '../src/kernel/useKernel'
import { setLang, setServerDictionaries } from '../src/i18n/i18n'
import pluginsFixture from './fixtures/kernel/plugins.json'
import i18nRu from './fixtures/kernel/i18n-ru.json'

const HEX_ID = /^[0-9a-f]{32}$/
const committed: Committed = { seq: 7, day_id: 'demo', plan_id: 'p1', version: 4, result: {} }

function answer(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } })
}

function stubFetch(...responses: Response[]) {
  const fetch = vi.fn(async (_url: string, _init?: RequestInit) => responses.shift() ?? answer(200, {}))
  vi.stubGlobal('fetch', fetch)
  return fetch
}

function sentHeaders(fetch: ReturnType<typeof stubFetch>, call = 0): Headers {
  return new Headers(fetch.mock.calls[call][1]?.headers)
}

function sentBody(fetch: ReturnType<typeof stubFetch>, call = 0): unknown {
  return JSON.parse(String(fetch.mock.calls[call][1]?.body))
}

async function failure(promise: Promise<unknown>): Promise<KernelError> {
  const error = await promise.then(
    () => null,
    (caught: unknown) => caught,
  )
  expect(error).toBeInstanceOf(KernelError)
  return error as KernelError
}

let tabStorage: Map<string, string>
let browserStorage: Map<string, string>

beforeEach(() => {
  tabStorage = new Map()
  browserStorage = new Map()
  vi.stubGlobal('sessionStorage', {
    getItem: (key: string) => tabStorage.get(key) ?? null,
    setItem: (key: string, value: string) => tabStorage.set(key, value),
  })
  vi.stubGlobal('localStorage', {
    getItem: (key: string) => browserStorage.get(key) ?? null,
    setItem: (key: string, value: string) => browserStorage.set(key, value),
  })
})

afterEach(() => {
  setLang('ru')
  setServerDictionaries({})
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('kernel requests', () => {
  it('sends a command with a fresh request id and the tab session', async () => {
    const fetch = stubFetch(answer(200, committed), answer(200, committed))

    const first = await command({ name: 'manual.move', args: { order: 'V-1' }, plan_id: 'p1', expected_version: 3 })
    await command({ name: 'manual.move', args: { order: 'V-2' }, plan_id: 'p1', expected_version: 4 })

    expect(first).toEqual(committed)
    expect(fetch.mock.calls[0][0]).toBe('/api/commands')
    expect(fetch.mock.calls[0][1]?.method).toBe('POST')
    expect(sentBody(fetch)).toEqual({
      name: 'manual.move',
      args: { order: 'V-1' },
      plan_id: 'p1',
      expected_version: 3,
      request_id: expect.stringMatching(HEX_ID),
    })
    expect(sentHeaders(fetch).get('X-Session')).toMatch(HEX_ID)
    expect(sentHeaders(fetch, 1).get('X-Session')).toBe(sentHeaders(fetch).get('X-Session'))
    expect((sentBody(fetch, 1) as Committed & { request_id: string }).request_id).not.toBe(
      (sentBody(fetch) as { request_id: string }).request_id,
    )
  })

  it('keeps the same actor in a new tab and migrates an existing tab session', async () => {
    const fetch = stubFetch(answer(200, committed), answer(200, committed), answer(200, committed))
    tabStorage.set('kernel-session', 'existing-tab')

    await command({ name: 'manual.move' })
    tabStorage.clear()
    await command({ name: 'kernel.undo' })

    expect(sentHeaders(fetch).get('X-Session')).toBe('existing-tab')
    expect(sentHeaders(fetch, 1).get('X-Session')).toBe('existing-tab')
    expect(browserStorage.get('kernel-session')).toBe('existing-tab')

    browserStorage.clear()
    await command({ name: 'kernel.undo' })
    expect(sentHeaders(fetch, 2).get('X-Session')).not.toBe('existing-tab')
  })

  it('retries a command that got no answer with the same request id', async () => {
    const move = { name: 'manual.move', plan_id: 'p1', expected_version: 3 }
    vi.stubGlobal('fetch', vi.fn(async () => Promise.reject(new TypeError('Failed to fetch'))))
    const lost = await failure(command(move))
    const fetch = stubFetch(answer(200, committed))

    await command(move, lost.requestId ?? undefined)

    expect(lost.status).toBe(0)
    expect(lost.requestId).toMatch(HEX_ID)
    expect(sentBody(fetch)).toMatchObject({ request_id: lost.requestId })
  })

  it('does not carry a request id over from a spread earlier call', async () => {
    const fetch = stubFetch(answer(200, committed))
    const earlier = { name: 'manual.move', plan_id: 'p1', expected_version: 3, request_id: 'old-1' }

    await command({ ...earlier, expected_version: 4 })

    expect((sentBody(fetch) as { request_id: string }).request_id).toMatch(HEX_ID)
  })

  it('gives the request id of a rejected operation', async () => {
    const fetch = stubFetch(answer(422, { detail: { reasons: [], violations: [] } }))

    const error = await failure(startOperation('import-orders', { day_id: 'demo' }))

    expect(error.requestId).toBe((sentBody(fetch) as { request_id: string }).request_id)
  })

  it('uses the paths and bodies of the kernel router', async () => {
    const running = { id: 'op1', kind: 'import', actor: { kind: 'session', id: 's', subject: null }, state: 'running', progress: null, message: null, result: null }
    const fetch = stubFetch(
      answer(200, pluginsFixture),
      answer(200, i18nRu),
      answer(200, { area: [] }),
      answer(200, running),
      answer(200, running),
      answer(200, running),
      answer(200, []),
    )

    expect(await plugins('p 1')).toEqual(pluginsFixture)
    expect(await dictionaries('ru', 'p1')).toEqual(i18nRu)
    expect(await query('reachability.zone', { engineer: 'E1', at: 600 })).toEqual({ area: [] })
    await startOperation('import-orders', { day_id: 'demo' })
    await operation('op/1')
    await cancelOperation('op1')
    await notifications('2026-10-19T10:00:00')

    const sent = fetch.mock.calls.map(([url, init]) => [init?.method ?? 'GET', url])
    expect(sent).toEqual([
      ['GET', '/api/plugins?plan_id=p+1'],
      ['GET', '/api/i18n/ru?plan_id=p1'],
      ['POST', '/api/queries/reachability.zone'],
      ['POST', '/api/operations/import-orders'],
      ['GET', '/api/operations/op%2F1'],
      ['POST', '/api/operations/op1/cancel'],
      ['GET', '/api/notifications?since=2026-10-19T10%3A00%3A00'],
    ])
    expect(sentBody(fetch, 2)).toEqual({ engineer: 'E1', at: 600 })
    expect(sentBody(fetch, 3)).toEqual({ name: 'import-orders', day_id: 'demo', request_id: expect.stringMatching(HEX_ID) })
  })

  it('asks for plugins of the deployer layer without a plan', async () => {
    const fetch = stubFetch(answer(200, []), answer(200, {}))

    await plugins()
    await dictionaries('en')

    expect(fetch.mock.calls.map(([url]) => url)).toEqual(['/api/plugins', '/api/i18n/en'])
  })
})

describe('kernel failures', () => {
  const move = { name: 'manual.move', plan_id: 'p1', expected_version: 3 }

  it('localizes Error.message while preserving structured reasons', async () => {
    setServerDictionaries({ ru: i18nRu })
    const reason = { key: 'kernel.query.unknown', params: { name: 'rating.engineer' } }
    stubFetch(answer(422, { detail: { reasons: [reason], violations: [] } }))

    const error = await failure(query('rating.engineer', { plan_id: 'p1', engineer_id: 'E1' }))

    expect(error.message).toBe('Запрос «rating.engineer» не найден')
    expect(error.reasons).toEqual([reason])
  })

  it('localizes unknown reasons and reason-free errors without showing internal keys or status text', () => {
    vi.spyOn(console, 'warn').mockImplementation(() => undefined)

    expect(new KernelError(422, { reasons: [{ key: 'kernel.unknown', params: {} }] }).message).toBe('Сервис планирования не выполнил запрос')
    expect(new KernelError(0).message).toBe('Сервис планирования не отвечает')
    expect(new KernelError(503).message).toBe('Сервис планирования не отвечает')
    setLang('en')
    expect(new KernelError(422, { reasons: [{ key: 'rating.unknown', params: {} }] }).message).toBe('The planning service did not complete the request')
    expect(new KernelError(500).message).toBe('The planning service did not complete the request')
  })

  it('gives the conflict body on 409', async () => {
    const conflict = { plan_id: 'p1', expected: 3, actual: 5, reason: { key: 'kernel.conflict', params: { plan: 'p1', expected: 3, actual: 5 } } }
    stubFetch(answer(409, { detail: conflict }))

    const error = await failure(command(move))

    expect(error.status).toBe(409)
    expect(error.conflict).toEqual(conflict)
    expect(error.reasons).toEqual([conflict.reason])
  })

  it('gives the reasons and violations of a rejected command on 422', async () => {
    const reasons = [{ key: 'kernel.request.reused', params: { request_id: 'r1' } }]
    const violations = [{ message: { key: 'kernel.violation.past', params: { engineer_id: 'E1', order_id: 'V-1' } }, order_id: 'V-1', engineer_id: 'E1' }]
    stubFetch(answer(422, { detail: { reasons, violations } }))

    const error = await failure(command(move))

    expect(error.status).toBe(422)
    expect(error.conflict).toBeNull()
    expect(error.reasons).toEqual(reasons)
    expect(error.violations).toEqual(violations)
  })

  it('gives a single message detail as the reason', async () => {
    const missing = { key: 'kernel.operation.missing', params: { operation: 'op1' } }
    stubFetch(answer(404, { detail: missing }))

    const error = await failure(operation('op1'))

    expect(error.status).toBe(404)
    expect(error.reasons).toEqual([missing])
  })

  it('gives no reasons for a schema error or a body that is not JSON', async () => {
    stubFetch(
      answer(422, { detail: [{ type: 'missing', loc: ['body', 'request_id'], msg: 'Field required' }] }),
      new Response('<html>', { status: 502 }),
    )

    expect((await failure(command(move))).reasons).toEqual([])
    expect((await failure(command(move))).status).toBe(502)
  })

  it('does not send a body over 1 MB', async () => {
    const fetch = stubFetch()

    const error = await failure(command({ ...move, args: { text: 'я'.repeat(512 * 1024) } }))

    expect(fetch).not.toHaveBeenCalled()
    expect(error.status).toBe(413)
    expect(error.reasons).toEqual([{ key: 'kernel.body.too-large', params: { max_mb: 1 } }])
  })

  it('reports an unreachable service as status 0', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => Promise.reject(new TypeError('Failed to fetch'))))

    expect((await failure(plugins())).status).toBe(0)
  })
})

describe('request id', () => {
  it('is made from getRandomValues when randomUUID is missing, as on http://<IP>', () => {
    vi.stubGlobal('crypto', { getRandomValues: (bytes: Uint8Array) => bytes.fill(171) })

    expect(requestId()).toBe('ab'.repeat(16))
  })
})

describe('kernel presence', () => {
  it('is off when /api/plugins answers 404', async () => {
    stubFetch(answer(404, { detail: 'Нет такого метода API: /api/plugins' }))

    expect(await loadKernel(null)).toEqual({ state: 'off', plugins: [] })
  })

  it('is off when the service is down or the answer is not a list', async () => {
    stubFetch(new Response('<!doctype html>', { status: 200 }), answer(200, { detail: 'not a list' }))

    expect((await loadKernel(null)).state).toBe('off')
    expect((await loadKernel(null)).state).toBe('off')
    vi.stubGlobal('fetch', vi.fn(async () => Promise.reject(new TypeError('Failed to fetch'))))
    expect((await loadKernel(null)).state).toBe('off')
  })

  it('is off when the list does not hold plugin statuses', async () => {
    stubFetch(answer(200, [{}]), answer(200, [{ enabled: true, manifest: { id: 7, frontend: true } }]))

    expect((await loadKernel(null)).state).toBe('off')
    expect((await loadKernel(null)).state).toBe('off')
  })

  it('is on with the plugin statuses of the plan', async () => {
    const fetch = stubFetch(answer(200, pluginsFixture))

    expect(await loadKernel('p1')).toEqual({ state: 'on', plugins: pluginsFixture })
    expect(fetch.mock.calls[0][0]).toBe('/api/plugins?plan_id=p1')
  })

  it('falls back to the deployer plugins when the kernel does not know the plan', async () => {
    const missing = { key: 'kernel.plan.missing', params: { plan: 'p0121' } }
    const fetch = stubFetch(answer(404, { detail: missing }), answer(200, pluginsFixture))

    expect(await loadKernel('p0121')).toEqual({ state: 'on', plugins: pluginsFixture })
    expect(fetch.mock.calls.map(([url]) => url)).toEqual(['/api/plugins?plan_id=p0121', '/api/plugins'])
  })
})
