import { createContext, useContext, useMemo, useSyncExternalStore } from 'react'

import { startPlaces } from './geo'
import type { Scenario, Transport } from './types'

export type ColorMode = 'engineer' | 'office' | 'transport'

/* ds-allow-hardcode:start палитра цветов инженеров и офисов - исходные данные генератора, не оформление */
const PALETTE = [
  '#0078c0',
  '#5a8003',
  '#c53237',
  '#4240ec',
  '#008172',
  '#885537',
  '#a748c3',
  '#d02072',
  '#5a673e',
  '#843c50',
  '#017e9a',
  '#4a4c9d',
  '#9d5104',
  '#126e2a',
  '#866d1d',
]

const PALETTE_DARK = [
  '#1299ee',
  '#879701',
  '#ed5b65',
  '#3e7cff',
  '#669881',
  '#f34021',
  '#c175e6',
  '#f950b8',
  '#05a002',
  '#ba757d',
  '#07a1c1',
  '#ef43ef',
  '#c98501',
  '#0c9c57',
  '#9e8645',
]
/* ds-allow-hardcode:end */

const DARK_OF = new Map(PALETTE.map((color, index) => [color, PALETTE_DARK[index]]))
const GENERATED_DARK = new Map<string, string>()

const TRANSPORT_COLORS: Record<Transport, string> = {
  car: PALETTE[0],
  foot: PALETTE[13],
  bike: PALETTE[12],
  public: PALETTE[6],
}

const START_HUE = 255
const GOLDEN_ANGLE = 137.508
const LIGHT_LIGHTNESS = 0.54
const LIGHT_CHROMA = 0.15
const DARK_LIGHTNESS = 0.72
const DARK_CHROMA = 0.14
const GAMUT_STEP = 0.002
const HUE_CUE_GAP = 30
const NEUTRAL_TOKEN = '--eng-neutral'
const NEUTRAL_FALLBACK = '#8a949e' // ds-allow-hardcode: совпадает с токеном --eng-neutral для среды без DOM

interface Oklch {
  lightness: number
  chroma: number
  hue: number
}

function linearChannels({ lightness, chroma, hue }: Oklch): [number, number, number] {
  const a = chroma * Math.cos((hue * Math.PI) / 180)
  const b = chroma * Math.sin((hue * Math.PI) / 180)
  const l = (lightness + 0.3963377774 * a + 0.2158037573 * b) ** 3
  const m = (lightness - 0.1055613458 * a - 0.0638541728 * b) ** 3
  const s = (lightness - 0.0894841775 * a - 1.291485548 * b) ** 3

  return [
    4.0767416621 * l - 3.3077115913 * m + 0.2309699292 * s,
    -1.2684380046 * l + 2.6097574011 * m - 0.3413193965 * s,
    -0.0041960863 * l - 0.7034186147 * m + 1.707614701 * s,
  ]
}

function inGamut(channels: [number, number, number]): boolean {
  return channels.every((value) => value >= -1e-6 && value <= 1 + 1e-6)
}

function encode(value: number): number {
  return value <= 0.0031308 ? value * 12.92 : 1.055 * value ** (1 / 2.4) - 0.055
}

function toHex(channels: [number, number, number]): string {
  return `#${channels
    .map((value) => Math.round(Math.min(1, Math.max(0, encode(value))) * 255).toString(16).padStart(2, '0'))
    .join('')}`
}

function oklchToHex(lightness: number, chroma: number, hue: number): string {
  let current = chroma
  let channels = linearChannels({ lightness, chroma: current, hue })
  while (current > 0 && !inGamut(channels)) {
    current = Math.max(0, current - GAMUT_STEP)
    channels = linearChannels({ lightness, chroma: current, hue })
  }
  return toHex(channels)
}

function decodeChannels(hex: string): [number, number, number] {
  return [1, 3, 5].map((at) => {
    const value = parseInt(hex.slice(at, at + 2), 16) / 255
    return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4
  }) as [number, number, number]
}

export function colorHue(hex: string): number {
  const [r, g, b] = decodeChannels(hex)
  const l = Math.cbrt(0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b)
  const m = Math.cbrt(0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b)
  const s = Math.cbrt(0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b)
  const a = 1.9779984951 * l - 2.428592205 * m + 0.4505937099 * s
  const bb = 0.0259040371 * l + 0.7827717662 * m - 0.808675766 * s

  return ((Math.atan2(bb, a) * 180) / Math.PI + 360) % 360
}

const GENERATED: { light: string; dark: string }[] = []

function generatedColors(index: number): { light: string; dark: string } {
  const cached = GENERATED[index]
  if (cached) {
    return cached
  }
  const hue = (START_HUE + index * GOLDEN_ANGLE) % 360
  const pair = {
    light: oklchToHex(LIGHT_LIGHTNESS, LIGHT_CHROMA, hue),
    dark: oklchToHex(DARK_LIGHTNESS, DARK_CHROMA, hue),
  }
  GENERATED[index] = pair
  GENERATED_DARK.set(pair.light, pair.dark)
  return pair
}

function colorTable(engineerIds: readonly string[]): (engineerId: string) => string {
  const ids = [...new Set(engineerIds)].sort()
  const index = new Map(ids.map((id, position) => [id, position]))
  return (engineerId) => generatedColors(index.get(engineerId) ?? 0).light
}

export function engineerColor(engineerIds: string[], engineerId: string): string {
  return colorTable(engineerIds)(engineerId)
}

export function isFocusMuted(selected: readonly string[], engineerId: string): boolean {
  return selected.length > 0 && !selected.includes(engineerId)
}

export function secondaryCue(selected: readonly string[], hueOf: (engineerId: string) => number): Set<string> {
  const cues = new Set<string>()
  const seen: number[] = []
  for (const id of selected) {
    const hue = hueOf(id)
    if (seen.some((other) => hueGap(hue, other) < HUE_CUE_GAP)) {
      cues.add(id)
    }
    seen.push(hue)
  }
  return cues
}

function hueGap(first: number, second: number): number {
  const gap = Math.abs(first - second) % 360
  return Math.min(gap, 360 - gap)
}

function officeColors(scenario: Scenario): Record<string, string> {
  const colors: Record<string, string> = {}
  startPlaces(scenario).forEach((place, index) => {
    for (const engineer of place.engineers) colors[engineer.id] = PALETTE[index % PALETTE.length]
  })
  return colors
}

export function colorResolver(mode: ColorMode, scenario: Scenario): (engineerId: string) => string {
  const colorOf = colorTable(scenario.engineers.map((engineer) => engineer.id))
  if (mode === 'office') {
    const byOffice = officeColors(scenario)
    return (id) => byOffice[id] ?? colorOf(id)
  }
  if (mode === 'transport') {
    const transports = Object.fromEntries(scenario.engineers.map((engineer) => [engineer.id, engineer.transport]))
    return (id) => TRANSPORT_COLORS[transports[id] as Transport] ?? colorOf(id)
  }
  return colorOf
}

export const EngineerColorContext = createContext<(engineerId: string) => string>(() => PALETTE[0])
export const EngineerSelectionContext = createContext<readonly string[]>([])
export const EngineerHoverContext = createContext<string | null>(null)

export function useEngineerColor(): (engineerId: string) => string {
  const colorOf = useContext(EngineerColorContext)
  const theme = useSyncExternalStore(watchTheme, shownTheme, noTheme)

  return useMemo(() => (theme === 'dark' ? (engineerId: string) => darkColor(colorOf(engineerId)) : colorOf), [colorOf, theme])
}

export function darkColor(color: string): string {
  return GENERATED_DARK.get(color) ?? DARK_OF.get(color) ?? color
}

function useNeutralColor(): string {
  const theme = useSyncExternalStore(watchTheme, shownTheme, noTheme)

  return useMemo(() => {
    if (typeof document === 'undefined') {
      return NEUTRAL_FALLBACK
    }
    return getComputedStyle(document.documentElement).getPropertyValue(NEUTRAL_TOKEN).trim() || NEUTRAL_FALLBACK
  }, [theme])
}

export interface EngineerFocus {
  active: boolean
  selected: ReadonlySet<string>
  hovered: string | null
  colorOf: (engineerId: string) => string
  dimmed: (engineerId: string) => boolean
  opacityOf: (engineerId: string) => number
  cueOf: (engineerId: string) => 'solid' | 'alt'
}

const HOVER_SELECTED_OPACITY = 0.6
const HOVER_OTHER_OPACITY = 0.35

export function focusState(selected: readonly string[], colorOf: (engineerId: string) => string, neutral: string, hovered: string | null = null): EngineerFocus {
  const ids = new Set(selected)
  const cues = secondaryCue(selected, (id) => colorHue(colorOf(id)))
  const hover = hovered === null || hovered === '' ? null : hovered
  const held = (id: string) => ids.has(id) || id === hover

  return {
    active: ids.size > 0,
    selected: ids,
    hovered: hover,
    colorOf: (id) => {
      if (hover !== null && id !== hover) {
        return ids.has(id) ? colorOf(id) : neutral
      }
      return isFocusMuted(selected, id) && id !== hover ? neutral : colorOf(id)
    },
    dimmed: (id) => (hover === null ? isFocusMuted(selected, id) : id !== hover),
    opacityOf: (id) => {
      if (hover === null || id === hover) {
        return 1
      }
      return held(id) ? HOVER_SELECTED_OPACITY : HOVER_OTHER_OPACITY
    },
    cueOf: (id) => (cues.has(id) ? 'alt' : 'solid'),
  }
}

export function useEngineerFocus(): EngineerFocus {
  const colorOf = useEngineerColor()
  const neutral = useNeutralColor()
  const selected = useContext(EngineerSelectionContext)
  const hovered = useContext(EngineerHoverContext)

  return useMemo(() => focusState(selected, colorOf, neutral, hovered), [colorOf, neutral, selected, hovered])
}

const MAP_TOKENS = ['ink', 'on-mark', 'warn', 'warn-soft', 'faint', 'muted', 'surface', 'signal'] as const
export type MapColors = Record<(typeof MAP_TOKENS)[number], string>

export function useMapColors(): MapColors {
  const theme = useSyncExternalStore(watchTheme, shownTheme, shownTheme)

  return useMemo(() => {
    const style = getComputedStyle(document.documentElement)
    return Object.fromEntries(MAP_TOKENS.map((name) => [name, style.getPropertyValue(`--${name}`).trim()])) as MapColors
  }, [theme])
}

function noTheme(): string {
  return ''
}

function shownTheme(): string {
  return document.documentElement.dataset.theme ?? ''
}

function watchTheme(changed: () => void): () => void {
  const observer = new MutationObserver(changed)
  observer.observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] })
  return () => observer.disconnect()
}
