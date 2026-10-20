import { renderToString } from 'react-dom/server'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { hasFieldEvents } from '../src/day/day-mode'
import type { PluginStatus } from '../src/kernel/types'
import { kernelOf } from '../src/kernel/useKernel'
import plugin from '../src/plugins/engineer-link'
import { engineerAppUrl } from '../src/plugins/engineer-link/presence'
import { qrMatrix } from '../src/plugins/engineer-link/qr'
import fieldPlugins from './fixtures/kernel/field-events-plugins.json'
import basePlugins from './fixtures/kernel/plugins.json'
import reference from './fixtures/qr/segno-reference.json'

const rows = (matrix: boolean[][]) => matrix.map((row) => row.map((dark) => (dark ? '1' : '0')).join(''))

describe('engineer link QR', () => {
  it.each(Object.entries(reference))('matches the segno matrix for %s', (text, expected) => {
    expect(rows(qrMatrix(text, expected.mask))).toEqual(expected.rows)
  })

  it('picks a mask by itself and keeps the size of the version', () => {
    const [text, expected] = Object.entries(reference)[0]
    expect(qrMatrix(text)).toHaveLength(expected.rows.length)
  })

  it('refuses text longer than the largest supported version', () => {
    expect(() => qrMatrix('x'.repeat(400))).toThrow(/longer/)
  })
})

describe('engineer link section', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
  })

  it('links the engineer app page of the engineer and drops the editor state', () => {
    expect(engineerAppUrl('E 09', 'http://10.0.0.5:8000/?day=demo&plan=p1#x')).toBe('http://10.0.0.5:8000/?page=engineer-app.day&engineers=E+09')
  })

  it('draws the link and the QR for the selected engineer in the engineer card slot', () => {
    vi.stubGlobal('window', { location: { href: 'http://10.0.0.5:8000/?day=demo' } })
    const Section = plugin.slots!['engineer-card']!
    const html = renderToString(<Section dayId="demo" planId="p1" planVersion={1} selection={{ orders: [], engineers: ['E09'] }} at={600} workspace="day" />)
    expect(html).toContain('href="http://10.0.0.5:8000/?page=engineer-app.day&amp;engineers=E09"')
    expect(html).toContain('class="el-qr"')
  })

  it('draws nothing without a selected engineer', () => {
    const Section = plugin.slots!['engineer-card']!
    expect(renderToString(<Section dayId="demo" planId={null} planVersion={null} selection={{ orders: [], engineers: [] }} at={null} workspace="day" />)).toBe('')
  })
})

describe('field events provider', () => {
  it('opens execution only when field events and the engineer link are both enabled', () => {
    const field = fieldPlugins as unknown as PluginStatus[]
    expect(hasFieldEvents(kernelOf({ state: 'on', plugins: field }))).toBe(true)
    expect(hasFieldEvents(kernelOf({ state: 'on', plugins: field.map((status) => ({ ...status, enabled: false })) }))).toBe(false)
    expect(hasFieldEvents(kernelOf({ state: 'on', plugins: field.filter((status) => status.manifest.id !== 'engineer-link') }))).toBe(false)
    expect(hasFieldEvents(kernelOf({ state: 'on', plugins: basePlugins as unknown as PluginStatus[] }))).toBe(false)
    expect(hasFieldEvents(kernelOf({ state: 'off', plugins: [] }))).toBe(false)
  })
})
