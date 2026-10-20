import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

import { darkColor, engineerColor } from '../src/colors'

const CSS = readFileSync(new URL('../src/theme/tokens.css', import.meta.url), 'utf8')
const FROZEN = [...CSS.matchAll(/--frozen:\s*(#[0-9a-f]{6})/g)].map((match) => match[1])
const IDS = Array.from({ length: 15 }, (_, index) => `E-${index}`)
const LIGHT = IDS.map((id) => engineerColor(IDS, id))
const DARK = LIGHT.map(darkColor)
const DISTINCT = 25
const LIGHT_TILE = '#d2d2d2'
const DARK_TILE = '#353535'
const BAND = 60

function channels(hex: string): number[] {
  return [1, 3, 5].map((at) => {
    const value = parseInt(hex.slice(at, at + 2), 16) / 255
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4
  })
}

function lab(hex: string): number[] {
  const [r, g, b] = channels(hex)
  const x = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047
  const y = 0.2126 * r + 0.7152 * g + 0.0722 * b
  const z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883
  const f = (t: number) => (t > 0.008856 ? Math.cbrt(t) : 7.787 * t + 16 / 116)
  return [116 * f(y) - 16, 500 * (f(x) - f(y)), 200 * (f(y) - f(z))]
}

function luminance(hex: string): number {
  const [r, g, b] = channels(hex)
  return 0.2126 * r + 0.7152 * g + 0.0722 * b
}

function contrast(first: string, second: string): number {
  const [high, low] = [luminance(first), luminance(second)].sort((a, b) => b - a)
  return (high + 0.05) / (low + 0.05)
}

function hue(hex: string): number {
  const [, a, b] = lab(hex)
  return ((Math.atan2(b, a) * 180) / Math.PI + 360) % 360
}

function crowdedBand(palette: string[]): number {
  const hues = palette.map(hue)
  return Math.max(...Array.from({ length: 36 }, (_, step) => hues.filter((value) => (value - step * 10 + 360) % 360 < BAND).length))
}

function deltaE(first: string, second: string): number {
  const [a, b] = [lab(first), lab(second)]
  return Math.hypot(a[0] - b[0], a[1] - b[1], a[2] - b[2])
}

describe.each([
  ['light', LIGHT, LIGHT_TILE],
  ['dark', DARK, DARK_TILE],
])('engineer colors on the %s map', (_, palette, tile) => {
  it('give fifteen engineers fifteen different colors', () => {
    expect(new Set(palette).size).toBe(15)
  })

  it('keep every two engineers apart by CIELAB distance', () => {
    const close = palette.flatMap((first, index) => palette.slice(index + 1).filter((second) => deltaE(first, second) < DISTINCT).map((second) => `${first}/${second}`))

    expect(close).toEqual([])
  })

  it('keep engineers apart from the frozen visit fill in both themes', () => {
    expect(FROZEN).toHaveLength(2)
    const close = palette.flatMap((color) => FROZEN.filter((frozen) => deltaE(color, frozen) < DISTINCT).map((frozen) => `${color}/${frozen}`))

    expect(close).toEqual([])
  })

  it('stand out from the map tiles by at least 3:1', () => {
    expect(palette.filter((color) => contrast(color, tile) < 3)).toEqual([])
  })

  it('put no more than three colors into one hue band', () => {
    expect(crowdedBand(palette)).toBeLessThanOrEqual(3)
  })
})
