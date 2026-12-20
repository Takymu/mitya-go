import { describe, expect, it } from 'vitest'

import { colorHue, colorResolver, darkColor, engineerColor, focusState, secondaryCue } from '../src/colors'
import { mapFaded } from '../src/map/fade'
import type { Scenario } from '../src/types'

const DAY = Array.from({ length: 20 }, (_, index) => `E-${String((index * 7) % 20).padStart(2, '0')}`)
const FULL = [...DAY].sort()
const HUE_GAP = 100
const WHITE = '#ffffff'
const DARK_INK = '#1a1a1a'
const MIN_CONTRAST = 4.5

function scenarioOf(ids: string[]): Scenario {
  return {
    office: { address: 'Офис', lat: 55.7, lon: 37.6 },
    orders: [],
    events: [],
    engineers: ids.map((id) => ({
      id,
      name: id,
      skills: ['local'],
      transport: 'car',
      shift_start: '09:00',
      shift_end: '18:00',
      start: { address: 'Офис', lat: 55.7, lon: 37.6 },
    })),
  } as unknown as Scenario
}

function channels(hex: string): number[] {
  return [1, 3, 5].map((at) => {
    const value = parseInt(hex.slice(at, at + 2), 16) / 255
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4
  })
}

function luminance(hex: string): number {
  const [r, g, b] = channels(hex)
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

function contrast(first: string, second: string): number {
  const [high, low] = [luminance(first), luminance(second)].sort((a, b) => b - a)
  return (high + 0.05) / (low + 0.05)
}

function hueGap(first: number, second: number): number {
  const gap = Math.abs(first - second) % 360
  return Math.min(gap, 360 - gap)
}

describe('engineer colors', () => {
  it('builds the color index independently for every day list', () => {
    const monday = ['E-03', 'E-01', 'E-02']
    const tuesday = ['E-02', 'E-03']
    const mondayColors = colorResolver('engineer', scenarioOf(monday))
    const tuesdayColors = colorResolver('engineer', scenarioOf(tuesday))
    const reopened = colorResolver('engineer', scenarioOf(monday))

    expect(tuesdayColors('E-02')).toBe(engineerColor(tuesday, 'E-02'))
    expect(tuesdayColors('E-02')).not.toBe(mondayColors('E-02'))
    expect([...monday].sort().map(mondayColors)).toEqual([...monday].sort().map(reopened))
  })

  it('keeps every engineer color when only a subset is listed', () => {
    const colorOf = colorResolver('engineer', scenarioOf(FULL))
    const subset = FULL.filter((_, index) => index % 3 === 0)

    expect(subset.length).toBeLessThan(FULL.length)
    expect(subset.map(colorOf)).toEqual(subset.map((id) => engineerColor(FULL, id)))
  })

  it('sorts the list before choosing a color', () => {
    const ids = [...FULL].sort()
    const reversed = [...ids].reverse()

    expect(ids.map((id) => engineerColor(reversed, id))).toEqual(ids.map((id) => engineerColor(ids, id)))
  })

  it('gives five hundred engineers five hundred valid hex colors', () => {
    const ids = Array.from({ length: 500 }, (_, index) => `E-${String(index).padStart(3, '0')}`)
    const colors = ids.map((id) => engineerColor(ids, id))

    expect(colors).toHaveLength(500)
    expect(colors.filter((color) => !/^#[0-9a-f]{6}$/.test(color))).toEqual([])
  })

  it('puts at least one hundred degrees of hue between consecutive engineers', () => {
    const ids = Array.from({ length: 500 }, (_, index) => `E-${String(index).padStart(3, '0')}`)
    const hues = ids.map((id) => colorHue(engineerColor(ids, id)))
    const close = hues.flatMap((hue, index) => (index === 0 || hueGap(hue, hues[index - 1]) >= HUE_GAP ? [] : [index]))

    expect(close).toEqual([])
  })

  it('keeps white labels readable on the first fifty light colors', () => {
    const ids = Array.from({ length: 50 }, (_, index) => `E-${String(index).padStart(3, '0')}`)
    const faint = ids.map((id) => engineerColor(ids, id)).filter((color) => contrast(color, WHITE) < MIN_CONTRAST)

    expect(faint).toEqual([])
  })

  it('keeps dark labels readable on the first fifty dark colors', () => {
    const ids = Array.from({ length: 50 }, (_, index) => `E-${String(index).padStart(3, '0')}`)
    const faint = ids.map((id) => darkColor(engineerColor(ids, id))).filter((color) => contrast(color, DARK_INK) < MIN_CONTRAST)

    expect(faint).toEqual([])
  })

  it('generates a separate dark color for every engineer', () => {
    const ids = Array.from({ length: 20 }, (_, index) => `E-${String(index).padStart(3, '0')}`)
    const light = ids.map((id) => engineerColor(ids, id))
    const dark = light.map(darkColor)

    expect(dark.filter((color) => !/^#[0-9a-f]{6}$/.test(color))).toEqual([])
    expect(dark).not.toEqual(light)
  })
})

describe('engineer focus', () => {
  it('fades only engineers outside a two-engineer selection on the map', () => {
    const colors: Record<string, string> = { 'E-01': '#111111', 'E-02': '#222222', 'E-03': '#333333' }
    const focus = focusState(['E-01', 'E-02'], (id) => colors[id], '#8a949e')
    const base = { affected: null, hoverEngineer: null, dimmed: new Set<string>(), loneOrder: false, focus, focusedEngineer: null, group: null }

    expect(focus.active).toBe(true)
    expect([...focus.selected]).toEqual(['E-01', 'E-02'])
    expect(mapFaded('E-01', base)).toBe(false)
    expect(mapFaded('E-02', base)).toBe(false)
    expect(mapFaded('E-03', base)).toBe(true)
    expect(focus.colorOf('E-01')).toBe('#111111')
    expect(focus.colorOf('E-03')).toBe('#8a949e')
  })

  it('keeps the map fade on the order engineer when no engineers are selected', () => {
    const focus = focusState([], (id) => id, '#8a949e')
    const base = { affected: null, hoverEngineer: null, dimmed: new Set<string>(), loneOrder: false, focus, focusedEngineer: 'E-01', group: null }

    expect(mapFaded('E-01', base)).toBe(false)
    expect(mapFaded('E-02', base)).toBe(true)
  })

  it('gives a hovered engineer a temporary second focus', () => {
    const colors: Record<string, string> = { 'E-01': '#111111', 'E-02': '#222222', 'E-03': '#333333' }
    const focus = focusState(['E-01'], (id) => colors[id], '#8a949e', 'E-02')

    expect(focus.hovered).toBe('E-02')
    expect(focus.colorOf('E-01')).toBe('#111111')
    expect(focus.colorOf('E-02')).toBe('#222222')
    expect(focus.colorOf('E-03')).toBe('#8a949e')
    expect(focus.dimmed('E-02')).toBe(false)
    expect(focus.dimmed('E-01')).toBe(true)
    expect(focus.dimmed('E-03')).toBe(true)
    expect(focus.opacityOf('E-02')).toBe(1)
    expect(focus.opacityOf('E-01')).toBe(0.6)
    expect(focus.opacityOf('E-03')).toBe(0.35)
  })

  it('restores the selection view when the hover ends', () => {
    const colors: Record<string, string> = { 'E-01': '#111111', 'E-02': '#222222', 'E-03': '#333333' }
    const focus = focusState(['E-01'], (id) => colors[id], '#8a949e')

    expect(focus.hovered).toBeNull()
    expect(focus.colorOf('E-01')).toBe('#111111')
    expect(focus.colorOf('E-02')).toBe('#8a949e')
    expect(focus.dimmed('E-01')).toBe(false)
    expect(focus.dimmed('E-02')).toBe(true)
    expect(focus.opacityOf('E-01')).toBe(1)
    expect(focus.opacityOf('E-02')).toBe(1)
  })

  it('marks the second of two close hues with a second cue', () => {
    const hues: Record<string, number> = { 'E-01': 10, 'E-02': 25, 'E-03': 180 }

    expect([...secondaryCue(['E-01', 'E-02', 'E-03'], (id) => hues[id])]).toEqual(['E-02'])
  })
})
