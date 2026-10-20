// @vitest-environment jsdom
import { act, createElement } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { DataContext } from '../src/data/hooks'
import { createDataStore, type QueryName } from '../src/data/store'
import { takeToken } from '../src/plugins/engineer-app/field'
import { EngineerDayPage } from '../src/plugins/engineer-app/EngineerDayPage'

let root: Root | null = null
let host: HTMLDivElement | null = null
const TOKEN = 'f'.repeat(64)

async function page(engineerId = 'E10', token: string | null = TOKEN, identity: string | number = engineerId) {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  localStorage.clear()
  window.history.replaceState(null, '', `/?page=engineer-app.day&day=demo&engineers=${engineerId}${token === null ? '' : `#token=${token}`}`)
  const fetcher = vi.fn(async (path: string, init: RequestInit) => {
    const name = decodeURIComponent(path.split('/').pop()!)
    if (name === 'engineer-link.me') {
      return typeof identity === 'number'
        ? new Response(JSON.stringify({ detail: { key: 'kernel.actor.unknown', params: {} } }), { status: identity })
        : new Response(JSON.stringify({ engineer_id: identity }))
    }
    if (name === 'kernel.day') {
      return new Response(JSON.stringify({ ...fixture('kernel.day'), clock_s: 36000, actual: {} }))
    }
    if (name === 'kernel.field') {
      return new Response(JSON.stringify({ engineers: {} }))
    }
    if (path === '/api/commands') {
      return new Response('{}')
    }
    return new Response(JSON.stringify(fixture(name as QueryName)))
  })
  vi.stubGlobal('fetch', fetcher)
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => root!.render(createElement(DataContext.Provider, { value: createDataStore(fixtureTransport()) }, createElement(EngineerDayPage))))
  return fetcher
}

afterEach(async () => {
  await act(async () => root?.unmount())
  root = null
  host?.remove()
  host = null
  localStorage.clear()
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('engineer phone access', () => {
  it('authenticates every read and shows the ordered route with customer windows', async () => {
    const fetcher = await page()
    expect(host!.textContent).toContain('Заявки на сегодня')
    expect(host!.textContent).toContain('смена 10:00-22:00')
    expect(host!.querySelectorAll('.ea-primary')).toHaveLength(1)
    expect(host!.querySelector('.ea-row-main')!.textContent).toContain('Окно клиента')
    for (const [, init] of fetcher.mock.calls) {
      expect(init.headers).toMatchObject({ Authorization: `Bearer ${TOKEN}` })
    }
    expect(window.location.hash).toBe('')
  })

  it('lets keyboard users focus the named route scroll area', async () => {
    await page()
    const route = host!.querySelector<HTMLElement>('.ea-scroll')!
    expect(route.tabIndex).toBe(0)
    expect(route.getAttribute('aria-label')).toBe('Маршрут на сегодня')
    route.focus()
    expect(document.activeElement).toBe(route)
  })

  it('gives the route and order list distinct landmark names', async () => {
    await page()
    const route = host!.querySelector('.ea-scroll[role="region"]')!
    const list = host!.querySelector('.ea-list')!

    expect(route.getAttribute('aria-label')).toBe('Маршрут на сегодня')
    expect(list.getAttribute('aria-label')).toBe('Заявки на сегодня')
  })

  it('refuses a malformed token before reading the route', async () => {
    const fetcher = await page('E10', 'wrong-token')
    expect(host!.textContent).toContain('Ссылка недействительна')
    expect(fetcher).not.toHaveBeenCalled()
    expect(host!.querySelector('.ea-card')).toBeNull()
  })

  it('refuses a missing token before reading the route', async () => {
    const fetcher = await page('E10', null)
    expect(host!.textContent).toContain('Ссылка недействительна')
    expect(fetcher).not.toHaveBeenCalled()
  })

  it('refuses another engineer token before reading the route', async () => {
    const fetcher = await page('E10', TOKEN, 'E01')
    expect(host!.textContent).toContain('Ссылка недействительна')
    expect(fetcher.mock.calls.map(([path]) => path)).toEqual(['/api/queries/engineer-link.me'])
  })

  it('refuses a revoked token before reading the route', async () => {
    const fetcher = await page('E10', TOKEN, 401)
    expect(host!.textContent).toContain('Ссылка недействительна')
    expect(fetcher.mock.calls.map(([path]) => path)).toEqual(['/api/queries/engineer-link.me'])
  })

  it('does not reuse a saved token when the new link is malformed', () => {
    localStorage.setItem('engineer-app.token.E10', TOKEN)
    window.history.replaceState(null, '', '/#token=wrong-token')
    expect(takeToken('E10')).toBeNull()
    expect(localStorage.getItem('engineer-app.token.E10')).toBeNull()
    expect(window.location.hash).toBe('')
  })

  it('sends only the next stage once and includes available GPS', async () => {
    const fetcher = await page()
    vi.stubGlobal('navigator', { geolocation: { getCurrentPosition: (done: PositionCallback) => done({ coords: { latitude: 55.75, longitude: 37.61 } } as GeolocationPosition) } })
    const button = () => host!.querySelector<HTMLButtonElement>('.ea-primary')!
    expect(button().textContent).toContain('Выехал')
    await act(async () => {
      button().click()
      button().click()
    })
    const events = () => fetcher.mock.calls.filter(([path]) => path === '/api/commands').flatMap(([, init]) => JSON.parse(init.body as string).args.events)
    expect(events().filter((event) => event.type === 'status').map((event) => event.status)).toEqual(['departed'])
    expect(events().find((event) => event.type === 'position')).toMatchObject({ engineer_id: 'E10', lat: 55.75, lon: 37.61, carrier: 'person' })
    expect(button().textContent).toContain('Прибыл')
    await act(async () => button().click())
    expect(button().textContent).toContain('Закончил')
    await act(async () => button().click())
    expect(events().filter((event) => event.type === 'status').map((event) => event.status)).toEqual(['departed', 'arrived', 'finished'])
    expect(button().textContent).toContain('Выехал')
  })

  it('shows an unknown engineer after checking the device identity', async () => {
    await page('E99')
    expect(host!.textContent).toContain('Инженер не найден')
  })
})
