// @vitest-environment jsdom
import { act, createElement, type ReactNode } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { DataContext } from '../src/data/hooks'
import { createDataStore, type QueryName } from '../src/data/store'
import { EngineerDay } from '../src/plugins/engineer-app/EngineerDay'
import { EngineerDayPage } from '../src/plugins/engineer-app/EngineerDayPage'

const camera = vi.hoisted(() => ({ fitBounds: vi.fn(), setView: vi.fn(), invalidateSize: vi.fn(), getZoom: () => 15, getContainer: () => document.body }))

vi.mock('react-leaflet', () => ({
  MapContainer: ({ children }: { children: ReactNode }) => <div className="navigation-map" tabIndex={0}>{children}</div>,
  TileLayer: ({ attribution }: { attribution: string }) => <div data-attribution={attribution} />,
  Tooltip: ({ children }: { children: ReactNode }) => <span>{children}</span>,
  Marker: ({ position, title }: { position: number[]; title: string }) => <span data-position={JSON.stringify(position)} title={title} />,
  Polyline: ({ positions }: { positions: number[][] }) => <div data-route={JSON.stringify(positions)} />,
  useMap: () => camera,
  useMapEvents: () => null,
}))

let root: Root | null = null
let host: HTMLDivElement | null = null
let received: PositionCallback
let refused: PositionErrorCallback
const watchPosition = vi.fn((next: PositionCallback, fail: PositionErrorCallback) => {
  received = next
  refused = fail
  return 7
})
const clearWatch = vi.fn()

async function page(mode?: string) {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  vi.stubGlobal('navigator', { userAgent: 'jsdom', platform: 'Linux', geolocation: { watchPosition, clearWatch, getCurrentPosition: vi.fn() } })
  localStorage.clear()
  const fetcher = vi.fn().mockResolvedValue(new Response('{}'))
  vi.stubGlobal('fetch', fetcher)
  const view = fixture('kernel.plan')
  const original = view.engineers.find((item) => item.id === 'E10')!
  const engineer = { ...original, mode: mode ?? original.mode }
  const transport = fixtureTransport()
  const query = vi.fn(async <T,>(name: string, args: Record<string, unknown>) => {
    if (name === 'kernel.field') {
      return { engineers: {} } as T
    }
    if (name === 'parking.plan') {
      return { visits: [] } as T
    }
    if (name === 'travel-transit.trip') {
      const path = [[55.7, 37.7], [55.71, 37.71]]
      return { trips: [[
        { mode: 'walk', path, text: { key: 'travel-transit.walk', params: { minutes: 2 } } },
        { mode: 'bus', path, text: { key: 'travel-transit.ride', params: { mode: 'bus', line: '727', board: 'Районный центр «Высота»', alight: 'Волжский бульвар', wait: 8, minutes: 4 } } },
        { mode: 'walk', path, text: { key: 'travel-transit.walk', params: { minutes: 3 } } },
      ]] } as T
    }
    return transport.query<T>(name, args)
  })
  const store = createDataStore(fixtureTransport({ query }))
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => root!.render(createElement(DataContext.Provider, { value: store }, createElement(EngineerDay, { view, plan: view.plan!, day: { ...fixture('kernel.day'), clock_s: 36000, actual: {} }, engineer, token: 'f'.repeat(64), onDenied: vi.fn() }))))
  return { fetcher, query }
}

function button(label: string) {
  return Array.from(host!.querySelectorAll<HTMLButtonElement>('button')).find((item) => item.textContent?.trim() === label)!
}

async function openNavigation() {
  await act(async () => {
    button('Навигатор').click()
    await import('../src/plugins/engineer-app/EngineerNavigation')
  })
}

afterEach(async () => {
  await act(async () => root?.unmount())
  root = null
  host?.remove()
  host = null
  localStorage.clear()
  vi.clearAllMocks()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('engineer in-app navigator', () => {
  it('renders supplied bus, stops and walk instructions without a server dictionary', async () => {
    await page('public')
    await openNavigation()
    const stages = host!.querySelector('.ea-nav-stage-list')!.textContent!
    expect(stages).toContain('Автобус 727')
    expect(stages).toContain('Районный центр «Высота»')
    expect(stages).toContain('Волжский бульвар')
    expect(stages).toContain('ожидание 8 мин')
    expect(stages).toContain('Пешком 2 мин')
    expect(stages).not.toContain('travel-transit.')
    const attribution = host!.querySelector('[data-attribution]')!.getAttribute('data-attribution')!
    expect(attribution).toContain('data.mos.ru')
    expect(attribution).toContain('creativecommons.org/licenses/by/4.0/')
    expect(attribution).toContain('расписание сжато в дневные интервалы')
  })

  it('opens by keyboard activation, focuses Back and returns focus to Navigator on Escape', async () => {
    const { query } = await page()
    const trigger = button('Навигатор')
    expect(trigger.tagName).toBe('BUTTON')
    expect(watchPosition).not.toHaveBeenCalled()
    await openNavigation()
    const requests = query.mock.calls.filter(([name]) => name === 'kernel.paths')
    expect(requests.length).toBeGreaterThan(0)
    expect(requests.every(([, args]) => JSON.stringify(args.engineer_ids) === '["E10"]')).toBe(true)
    expect(host!.querySelector('.ea-navigation')).not.toBeNull()
    expect(host!.querySelector('.ea-scroll')).toBeNull()
    expect(document.activeElement).toBe(button('Назад'))
    expect(host!.textContent).toContain('Расстояние')
    expect(host!.textContent).toContain('Приезд по плану')
    expect(host!.querySelector('.ea-nav-external')!.getAttribute('href')).toContain('https://yandex.ru/maps/')
    await act(async () => button('Назад').dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })))
    expect(host!.querySelector('.ea-navigation')).toBeNull()
    expect(document.activeElement).toBe(button('Навигатор'))
    expect(clearWatch).toHaveBeenCalledWith(7)
  })

  it('follows phone position locally, sends nothing on location updates and keeps status actions available', async () => {
    const { fetcher } = await page()
    await openNavigation()
    expect(watchPosition).toHaveBeenCalledTimes(1)
    const follow = host!.querySelector<HTMLButtonElement>('.ea-nav-follow')!
    expect(follow.disabled).toBe(true)
    await act(async () => received({ coords: { latitude: 55.75, longitude: 37.61 } } as GeolocationPosition))
    expect(host!.querySelector('[title="Моё местоположение"]')!.getAttribute('data-position')).toBe('[55.75,37.61]')
    expect(camera.setView).toHaveBeenCalledWith([55.75, 37.61], 15, { animate: false })
    expect(follow.disabled).toBe(false)
    expect(fetcher).not.toHaveBeenCalled()
    await act(async () => {
      host!.querySelector<HTMLButtonElement>('.ea-primary')!.click()
      host!.querySelector<HTMLButtonElement>('.ea-primary')!.click()
    })
    const events = fetcher.mock.calls.flatMap(([, init]) => JSON.parse(init.body).args.events)
    expect(events.map((event: { status: string }) => event.status)).toEqual(['departed'])
    expect(host!.querySelector('.ea-primary')!.textContent).toContain('Прибыл')
    await act(async () => button('Назад').click())
    expect(clearWatch).toHaveBeenCalledWith(7)
  })

  it('shows location refusal without hiding the route or status action and cleans up on unmount', async () => {
    await page()
    await openNavigation()
    await act(async () => refused({ code: 1 } as GeolocationPositionError))
    expect(host!.textContent).toContain('Доступ к местоположению запрещён')
    expect(host!.querySelector('.ea-nav-external')).not.toBeNull()
    expect(host!.querySelector('.ea-primary')).not.toBeNull()
    await act(async () => root!.unmount())
    root = null
    expect(clearWatch).toHaveBeenCalledTimes(1)
    expect(clearWatch).toHaveBeenCalledWith(7)
    await act(async () => received({ coords: { latitude: 55, longitude: 37 } } as GeolocationPosition))
    expect(host!.textContent).toBe('')
  })

  it.each(['offline', 'unauthorized'])('handles an authenticated navigation refresh becoming %s', async (failure) => {
    vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
    vi.stubGlobal('navigator', { userAgent: 'jsdom', platform: 'Linux', geolocation: { watchPosition, clearWatch, getCurrentPosition: vi.fn() } })
    localStorage.clear()
    window.history.replaceState(null, '', `/?page=engineer-app.day&day=demo&engineers=E10#token=${'f'.repeat(64)}`)
    let refreshed = false
    let refresh: () => void = () => undefined
    vi.spyOn(window, 'setInterval').mockImplementation((callback) => {
      refresh = callback as () => void
      return 1
    })
    vi.stubGlobal('fetch', vi.fn(async (path: string) => {
      if (refreshed) {
        if (failure === 'offline') {
          throw new TypeError('offline')
        }
        return new Response(JSON.stringify({ detail: { reasons: [{ key: 'engineer-link.token.missing', params: {} }], violations: [] } }), { status: 401 })
      }
      const name = decodeURIComponent(path.split('/').pop()!)
      if (name === 'engineer-link.me') {
        return new Response(JSON.stringify({ engineer_id: 'E10' }))
      }
      if (name === 'parking.plan') {
        return new Response(JSON.stringify({ visits: [] }))
      }
      if (name === 'kernel.field') {
        return new Response(JSON.stringify({ engineers: {} }))
      }
      return new Response(JSON.stringify(fixture(name as QueryName)))
    }))
    host = document.createElement('div')
    document.body.append(host)
    root = createRoot(host)
    await act(async () => root!.render(createElement(DataContext.Provider, { value: createDataStore(fixtureTransport()) }, createElement(EngineerDayPage))))
    await openNavigation()
    expect(host!.querySelector('.navigation-map')).not.toBeNull()
    refreshed = true
    await act(async () => refresh())

    if (failure === 'offline') {
      expect(host!.querySelector('.navigation-map')).not.toBeNull()
      expect(host!.querySelector('.ea-primary')).not.toBeNull()
      expect(clearWatch).not.toHaveBeenCalled()
    } else {
      expect(host!.querySelector('.navigation-map')).toBeNull()
      expect(host!.textContent).toContain('Ссылка недействительна')
      expect(clearWatch).toHaveBeenCalledWith(7)
    }
  })
})
