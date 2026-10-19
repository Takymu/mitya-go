import { readFileSync } from 'node:fs'
import { createElement } from 'react'
import { renderToString } from 'react-dom/server'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { followTheme, useCorners, useTheme } from '../src/theme/theme'

const CSS = readFileSync(new URL('../src/theme/tokens.css', import.meta.url), 'utf8')
const THEMES = {
  light: tokens(":root, :root[data-theme='light']"),
  dark: tokens(":root[data-theme='dark']"),
}
const TEXT = ['--ink', '--muted', '--faint']
const BACKGROUNDS = ['--surface', '--surface-2', '--ground', '--panel']
const STATUS_TEXT = ['--signal', '--signal-ink', '--good', '--warn', '--bad', '--frozen']
const FILLS = ['--signal', '--signal-ink', '--bad']
const CHIPS: [string, string][] = [
  ['--signal-ink', '--signal-soft'],
  ['--good', '--good-soft'],
  ['--warn', '--warn-soft'],
  ['--bad', '--bad-soft'],
  ['--frozen', '--frozen-soft'],
  ['--muted', '--surface-2'],
  ['--faint', '--surface-2'],
]
const MARKS = ['--focus', '--tray-calm', '--tray-attention', '--tray-problem']
const TEXT_AA = 4.5
const UI_AA = 3

function tokens(selector: string): Record<string, string> {
  const start = CSS.indexOf(`${selector} {`)
  const body = CSS.slice(CSS.indexOf('{', start) + 1, CSS.indexOf('}', start))
  const found: Record<string, string> = {}
  for (const declaration of body.split(';')) {
    const colon = declaration.indexOf(':')
    const name = declaration.slice(0, colon).trim()
    if (name.startsWith('--')) {
      found[name] = declaration.slice(colon + 1).trim()
    }
  }
  return found
}

function luminance(hex: string): number {
  const [r, g, b] = [1, 3, 5].map((at) => {
    const channel = parseInt(hex.slice(at, at + 2), 16) / 255
    return channel <= 0.03928 ? channel / 12.92 : ((channel + 0.055) / 1.055) ** 2.4
  })
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

function contrast(first: string, second: string): number {
  const [light, dark] = [luminance(first), luminance(second)].sort((a, b) => b - a)
  return (light + 0.05) / (dark + 0.05)
}

function pairs(foregrounds: string[], backgrounds: string[]): [string, string][] {
  return foregrounds.flatMap((foreground) => backgrounds.map((background): [string, string] => [foreground, background]))
}

function memoryStorage(entries: Record<string, string>) {
  return { getItem: (key: string) => entries[key] ?? null, setItem: vi.fn() }
}

function fakeMedia(matches: boolean) {
  return Object.assign(new EventTarget(), { matches })
}

afterEach(() => {
  vi.unstubAllGlobals()
})

describe('tokens.css', () => {
  it('reads both themes', () => {
    expect(THEMES.light['--ink']).toBe('#1b2631')
    expect(THEMES.dark['--ink']).toMatch(/^#[0-9a-f]{6}$/)
  })

  it('gives every light token a dark value and nothing more', () => {
    expect(Object.keys(THEMES.dark).sort()).toEqual(Object.keys(THEMES.light).sort())
  })

  it.each(Object.entries(THEMES))('keeps text readable in the %s theme', (theme, colors) => {
    const checks = [
      ...pairs(TEXT, BACKGROUNDS),
      ...pairs(STATUS_TEXT, BACKGROUNDS),
      ...CHIPS,
      ...pairs(['--on-fill'], FILLS),
    ]

    for (const [foreground, background] of checks) {
      const ratio = contrast(colors[foreground], colors[background])
      expect(ratio, `${foreground} on ${background} in ${theme}: ${ratio.toFixed(2)}`).toBeGreaterThanOrEqual(TEXT_AA)
    }
  })

  it.each(Object.entries(THEMES))('keeps focus and tray dots visible in the %s theme', (theme, colors) => {
    for (const [mark, background] of pairs(MARKS, BACKGROUNDS)) {
      const ratio = contrast(colors[mark], colors[background])
      expect(ratio, `${mark} on ${background} in ${theme}: ${ratio.toFixed(2)}`).toBeGreaterThanOrEqual(UI_AA)
    }
  })
})

describe('theme choice', () => {
  it('shows the chosen theme whatever the system prefers', () => {
    const root = { dataset: {} as DOMStringMap }

    followTheme('dark', root as HTMLElement, fakeMedia(false) as unknown as MediaQueryList)
    const dark = root.dataset.theme
    followTheme('light', root as HTMLElement, fakeMedia(true) as unknown as MediaQueryList)

    expect([dark, root.dataset.theme]).toEqual(['dark', 'light'])
  })

  it('follows the system until the choice changes', () => {
    const root = { dataset: {} as DOMStringMap }
    const media = fakeMedia(false)

    const stop = followTheme('system', root as HTMLElement, media as unknown as MediaQueryList)
    const first = root.dataset.theme
    media.matches = true
    media.dispatchEvent(new Event('change'))
    const second = root.dataset.theme
    stop()
    media.matches = false
    media.dispatchEvent(new Event('change'))

    expect([first, second, root.dataset.theme]).toEqual(['light', 'dark', 'dark'])
  })

  it('starts light with sharp corners', () => {
    vi.stubGlobal('localStorage', memoryStorage({}))
    const Probe = () => `${useTheme()[0]} ${useCorners()[0]}`

    expect(renderToString(createElement(Probe))).toBe('light sharp')
  })

  it('restores the stored theme and corners and ignores unknown values', () => {
    const Probe = () => `${useTheme()[0]} ${useCorners()[0]}`

    vi.stubGlobal('localStorage', memoryStorage({ 'ui-theme': 'system', 'ui-radius': 'soft' }))
    const stored = renderToString(createElement(Probe))
    vi.stubGlobal('localStorage', memoryStorage({ 'ui-theme': 'blue', 'ui-radius': 'round' }))
    const unknown = renderToString(createElement(Probe))

    expect([stored, unknown]).toEqual(['system soft', 'light sharp'])
  })
})
