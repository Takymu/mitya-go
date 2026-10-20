import { createContext, useContext, useMemo, useSyncExternalStore } from 'react'

import { startPlaces } from './geo'
import type { Scenario, Transport } from './types'

export type ColorMode = 'engineer' | 'office' | 'transport'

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

const DARK_OF = new Map(PALETTE.map((color, index) => [color, PALETTE_DARK[index]]))

const TRANSPORT_COLORS: Record<Transport, string> = {
  car: PALETTE[0],
  foot: PALETTE[13],
  bike: PALETTE[12],
  public: PALETTE[6],
}

export function engineerColor(engineerIds: string[], engineerId: string): string {
  const index = engineerIds.indexOf(engineerId)
  return PALETTE[(index < 0 ? 0 : index) % PALETTE.length]
}

function officeColors(scenario: Scenario): Record<string, string> {
  const colors: Record<string, string> = {}
  startPlaces(scenario).forEach((place, index) => {
    for (const engineer of place.engineers) colors[engineer.id] = PALETTE[index % PALETTE.length]
  })
  return colors
}

export function colorResolver(mode: ColorMode, scenario: Scenario): (engineerId: string) => string {
  const ids = scenario.engineers.map((engineer) => engineer.id)
  if (mode === 'office') {
    const byOffice = officeColors(scenario)
    return (id) => byOffice[id] ?? engineerColor(ids, id)
  }
  if (mode === 'transport') {
    const transports = Object.fromEntries(scenario.engineers.map((engineer) => [engineer.id, engineer.transport]))
    return (id) => TRANSPORT_COLORS[transports[id] as Transport] ?? engineerColor(ids, id)
  }
  return (id) => engineerColor(ids, id)
}

export const EngineerColorContext = createContext<(engineerId: string) => string>(() => PALETTE[0])

export function useEngineerColor(): (engineerId: string) => string {
  const colorOf = useContext(EngineerColorContext)
  const theme = useSyncExternalStore(watchTheme, shownTheme, noTheme)

  return useMemo(() => (theme === 'dark' ? (engineerId: string) => darkColor(colorOf(engineerId)) : colorOf), [colorOf, theme])
}

export function darkColor(color: string): string {
  return DARK_OF.get(color) ?? color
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
