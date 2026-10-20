import { createElement } from 'react'
import { renderToString } from 'react-dom/server'
import { afterEach, describe, expect, it, vi } from 'vitest'

const ENGINE_LIMIT_EN =
  'The calculation is too large for engine {engine}: {limit, select, routes {engineers} orders {orders} nodes {points} kinds {equipment kinds} zones {zones} total {largest cost sum} other {{limit}}} {value}, limit {max}'
const ENGINE_LIMIT_RU =
  'Для движка {engine} расчёт слишком велик: {limit, select, routes {инженеров} orders {заявок} nodes {точек} kinds {видов оборудования} zones {зон} total {наибольшая сумма цены} other {{limit}}} {value} при пределе {max}'

const KERNEL = {
  ru: {
    kernel: {
      'engine.limit': ENGINE_LIMIT_RU,
      'engine.features': 'Движок {engine} не умеет {features}, поэтому плагин {plugin} для него выключен',
      'route.start': 'Выезд в {start, time, short}',
      'only-ru': 'Только по-русски',
    },
  },
  en: {
    kernel: {
      'engine.limit': ENGINE_LIMIT_EN,
      'engine.features': 'Engine {engine} cannot handle {features}, so plugin {plugin} is off for it',
      'route.start': 'Leaves at {start, time, short}',
      broken: 'Unclosed {name',
    },
  },
}

function memoryStorage(entries: Record<string, string> = {}) {
  const items = new Map(Object.entries(entries))
  return {
    getItem: (key: string) => items.get(key) ?? null,
    setItem: (key: string, value: string) => {
      items.set(key, String(value))
    },
  }
}

async function freshI18n(stored: Record<string, string> = {}) {
  vi.resetModules()
  const storage = memoryStorage(stored)
  vi.stubGlobal('localStorage', storage)
  const i18n = await import('../src/i18n/i18n')
  const format = await import('../src/i18n/format')
  const provider = await import('../src/i18n/I18nProvider')
  return { ...i18n, ...format, ...provider, storage }
}

function plain(text: string) {
  return text.replace(/[  ]/g, ' ')
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('plural forms', () => {
  it('chooses the Russian form for 1, 2, 5 and 21 orders', async () => {
    const { tr } = await freshI18n()

    const forms = [1, 2, 5, 21].map((count) => tr('ui.common.orders', { count }))

    expect(forms).toEqual(['1 заявка', '2 заявки', '5 заявок', '21 заявка'])
  })

  it('chooses the English form', async () => {
    const { tr, setLang } = await freshI18n()
    setLang('en')

    const forms = [1, 2, 21].map((count) => tr('ui.common.orders', { count }))

    expect(forms).toEqual(['1 order', '2 orders', '21 orders'])
  })
})

describe('time of day from minutes', () => {
  const original = process.env.TZ

  afterEach(() => {
    process.env.TZ = original
  })

  it.each([
    ['Asia/Vladivostok', -600],
    ['UTC', 0],
  ])('formats 845 minutes as 14:05 and 2:05 PM in %s', async (zone, offset) => {
    process.env.TZ = zone
    expect(new Date(0).getTimezoneOffset()).toBe(offset)
    const { tr, setLang, setServerDictionaries, formatTime } = await freshI18n()
    setServerDictionaries(KERNEL)

    const ru = [tr('kernel.route.start', { start: 845 }), formatTime(845)]
    setLang('en')
    const en = [tr({ key: 'kernel.route.start', params: { start: 845 } }), formatTime(845)]

    expect(ru).toEqual(['Выезд в 14:05', '14:05'])
    expect(en.map(plain)).toEqual(['Leaves at 2:05 PM', '2:05 PM'])
  })
})

describe('messages from the server', () => {
  it('resolves the nested select of kernel.engine.limit', async () => {
    const { tr, setLang, setServerDictionaries } = await freshI18n()
    setServerDictionaries(KERNEL)
    setLang('en')

    const known = tr({ key: 'kernel.engine.limit', params: { engine: 'vroom', limit: 'routes', value: 120, max: 100 } })
    const other = tr({ key: 'kernel.engine.limit', params: { engine: 'vroom', limit: 'stops', value: 7, max: 5 } })

    expect(known).toBe('The calculation is too large for engine vroom: engineers 120, limit 100')
    expect(other).toBe('The calculation is too large for engine vroom: stops 7, limit 5')
  })

  it('formats a list parameter for the language', async () => {
    const { tr, setLang, setServerDictionaries } = await freshI18n()
    setServerDictionaries(KERNEL)
    const message = { key: 'kernel.engine.features', params: { engine: 'vroom', features: ['перерывы', 'навыки'], plugin: 'lunch' } }

    const ru = tr(message)
    setLang('en')
    const en = tr({ ...message, params: { ...message.params, features: ['breaks', 'skills', 'zones'] } })

    expect(ru).toBe('Движок vroom не умеет перерывы и навыки, поэтому плагин lunch для него выключен')
    expect(en).toBe('Engine vroom cannot handle breaks, skills, and zones, so plugin lunch is off for it')
  })

  it('returns a text of the old API as it is', async () => {
    const { tr } = await freshI18n()
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined)

    const text = tr('Нет инженера с нужным навыком в окне клиента.')

    expect(text).toBe('Нет инженера с нужным навыком в окне клиента.')
    expect(warn).not.toHaveBeenCalled()
  })
})

describe('missing texts', () => {
  it('falls back from English to Russian and gives readable text for unknown kernel messages', async () => {
    const { tr, setLang, setServerDictionaries } = await freshI18n()
    const warn = vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    setServerDictionaries(KERNEL)
    setLang('en')

    const russian = tr('kernel.only-ru')
    const key = tr({ key: 'kernel.nowhere', params: { x: 1 } })

    expect(russian).toBe('Только по-русски')
    expect(key).toBe('The planning service did not complete the request')
    expect(warn).toHaveBeenCalledTimes(2)
  })

  it('gives readable text when a kernel template cannot be formatted', async () => {
    const { tr, setLang, setServerDictionaries } = await freshI18n()
    vi.spyOn(console, 'warn').mockImplementation(() => undefined)
    setServerDictionaries(KERNEL)
    setLang('en')

    expect(tr('kernel.broken', { name: 'x' })).toBe('The planning service did not complete the request')
    expect(tr('kernel.route.start')).toBe('The planning service did not complete the request')
  })

  it('uses a localized fallback for unknown structured plugin messages', async () => {
    const { tr, setLang } = await freshI18n()
    vi.spyOn(console, 'warn').mockImplementation(() => undefined)

    expect(tr({ key: 'rating.unknown', params: {} })).toBe('Сервис планирования не выполнил запрос')
    setLang('en')
    expect(tr({ key: 'rating.unknown', params: {} })).toBe('The planning service did not complete the request')
    expect(tr('ui.missing')).toBe('ui.missing')
  })
})

describe('language', () => {
  it('translates with tr() and useT() without a provider in Russian', async () => {
    const { tr, useT } = await freshI18n()
    const Probe = () => useT()('ui.common.cancel')

    expect(tr('ui.common.cancel')).toBe('Отмена')
    expect(renderToString(createElement(Probe))).toBe('Отмена')
  })

  it('switches the language, stores it and tells subscribers', async () => {
    const { tr, setLang, subscribe, currentLang, storage } = await freshI18n()
    const listener = vi.fn()
    subscribe(listener)

    setLang('en')

    expect(currentLang()).toBe('en')
    expect(tr('ui.common.cancel')).toBe('Cancel')
    expect(storage.getItem('ui-lang')).toBe('en')
    expect(listener).toHaveBeenCalledTimes(1)
  })

  it('starts in the stored language and ignores an unknown one', async () => {
    const english = await freshI18n({ 'ui-lang': 'en' })
    const englishLang = english.currentLang()
    const englishText = english.tr('ui.common.save')
    const unknown = await freshI18n({ 'ui-lang': 'de' })

    expect([englishLang, englishText]).toEqual(['en', 'Save'])
    expect([unknown.currentLang(), unknown.tr('ui.common.save')]).toEqual(['ru', 'Сохранить'])
  })

  it('renders the provider children in the current language', async () => {
    const { I18nProvider, useT, useLang, tr } = await freshI18n({ 'ui-lang': 'en' })
    const Probe = () => `${useLang()} ${useT()('ui.common.apply')} ${tr('ui.common.close')}`

    const html = renderToString(createElement(I18nProvider, null, createElement(Probe)))

    expect(html).toBe('en Apply Close')
  })
})

describe('number and date formats', () => {
  it('formats numbers, km, percents, durations and the day in both languages', async () => {
    const { setLang, formatNumber, formatKm, formatPercent, formatDuration, formatDate } = await freshI18n()
    const sample = () => [formatNumber(12345), formatKm(1234.56), formatPercent(0.875), formatDuration(80), formatDuration(45), formatDuration(120), formatDate('2026-10-19')].map(plain)

    const ru = sample()
    setLang('en')
    const en = sample()

    expect(ru).toEqual(['12 345', '1 234,6 км', '88 %', '1 ч 20 мин', '45 мин', '2 ч', '19 октября 2026 г.'])
    expect(en).toEqual(['12,345', '1,234.6 km', '88%', '1 hr 20 min', '45 min', '2 hr', 'October 19, 2026'])
  })
})
