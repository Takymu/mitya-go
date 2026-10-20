import { renderToString } from 'react-dom/server'
import { afterEach, beforeAll, describe, expect, it } from 'vitest'
import { setLang, setServerDictionaries } from '../src/i18n/i18n'
import type { PluginStatus } from '../src/kernel/types'
import { toggled } from '../src/settings/PlanSettingsDialog'
import { PluginsPage } from '../src/settings/PluginsPage'
import { settingsSections } from '../src/settings/SettingsDialog'
import en from './fixtures/kernel/i18n-en.json'
import ru from './fixtures/kernel/i18n-ru.json'
import pluginsFixture from './fixtures/kernel/plugins.json'

const statuses = pluginsFixture as unknown as PluginStatus[]

function text(html: string): string {
  return html.replace(/<[^>]+>/g, ' ').replace(/&quot;/g, '"').replace(/\s+/g, ' ')
}

function page(list: PluginStatus[] = statuses): string {
  return text(renderToString(<PluginsPage statuses={list} />))
}

beforeAll(() => {
  setServerDictionaries({ ru, en })
})

afterEach(() => {
  setLang('ru')
})

describe('PluginsPage', () => {
  it('lists plugins in config order with their translated titles', () => {
    const html = page()

    const order = ['Обед', 'Адреса через DaData', 'Время на парковку', 'emergency-stress', 'Досягаемость'].map((title) => html.indexOf(title))
    expect(order.every((at) => at >= 0)).toBe(true)
    expect([...order].sort((a, b) => a - b)).toEqual(order)
    expect(html).toContain('Перерыв на обед в смене инженера')
  })

  it('shows both reasons of a disabled plugin in Russian', () => {
    const html = page()

    expect(html).toContain('Плагину «emergency-stress» нужна способность «replan», а её не даёт ни один включённый плагин')
    expect(html).toContain('Движок rust-vrp не умеет sync-visit, поэтому плагин emergency-stress для него выключен')
  })

  it('shows both reasons of a disabled plugin in English', () => {
    setLang('en')
    const html = page()

    expect(html).toContain('Plugin "emergency-stress" needs the capability "replan", and no enabled plugin provides it')
    expect(html).toContain('Engine rust-vrp cannot handle sync-visit, so plugin emergency-stress is off for it')
    expect(html).toContain('A lunch break in the engineer shift')
  })

  it('links each required capability to the plugin that provides it', () => {
    const roads: PluginStatus = {
      ...statuses[0],
      manifest: { ...statuses[0].manifest, id: 'travel-roads', provides: ['travel-time:car'], settings: {} },
    }
    const transit: PluginStatus = {
      ...statuses[0],
      manifest: { ...statuses[0].manifest, id: 'travel-transit', requires: ['travel-time:car'], settings: {} },
      providers: { 'travel-time:car': 'travel-roads' },
    }
    const html = renderToString(<PluginsPage statuses={[...statuses, roads, transit]} />)

    expect(text(html)).toContain('travel-time:car → travel-roads')
    expect(text(html)).toContain('geocoder → Адреса через DaData')
    expect(html).toContain('href="#pl-travel-roads"')
    expect(html).toContain('id="pl-travel-roads"')
  })

  it('shows the plugin and contract versions', () => {
    expect(page()).toContain(statuses[0].manifest.version)
  })
})

describe('settingsSections', () => {
  it('has the plugins section only with the kernel on', () => {
    expect(settingsSections('on')).toEqual(['general', 'plugins'])
    expect(settingsSections('off')).toEqual(['general'])
    expect(settingsSections('loading')).toEqual(['general'])
  })
})

describe('toggled', () => {
  const variant = { plugins: ['engine-ortools', 'travel-roads'], settings: { kernel: { engine: 'engine-ortools', seed: 1 } } }

  it('clears the engine when its plugin is turned off', () => {
    expect(toggled(variant, 'engine-ortools', false)).toEqual({
      plugins: ['travel-roads'],
      settings: { kernel: { engine: null, seed: 1 } },
    })
  })

  it('keeps the engine when another plugin is turned off or on', () => {
    expect(toggled(variant, 'travel-roads', false).settings).toEqual(variant.settings)
    expect(toggled(variant, 'engine-alns', true).plugins).toEqual(['engine-ortools', 'travel-roads', 'engine-alns'])
  })
})
