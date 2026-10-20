import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const CSS = readFileSync(new URL('../src/theme/tokens.css', import.meta.url), 'utf8')

const BASE = block(/(?:^|\n):root \{/)
const LIGHT = block(/(?:^|\n):root, :root\[data-theme='light'\] \{/)
const DARK = block(/(?:^|\n):root\[data-theme='dark'\] \{/)

const GROUPS: Record<string, string[]> = {
  line: ['--line-1', '--line-2', '--line-3', '--line-4'],
  row: ['--row-s', '--row-m', '--row-l', '--row-xl'],
  control: ['--control-s', '--control-m', '--control-l'],
  icon: ['--icon-s', '--icon-m', '--icon-l'],
  marker: ['--marker-xs', '--marker-s', '--marker-m', '--marker-l', '--marker-xl', '--marker-2xl'],
  panel: [
    '--panel-left-min',
    '--panel-left',
    '--panel-left-max',
    '--panel-right-min',
    '--panel-right',
    '--panel-right-max',
    '--panel-dialog',
    '--panel-dialog-wide',
    '--page-min',
  ],
  column: ['--col-s', '--col-m', '--col-l', '--col-xl', '--col-2xl', '--col-3xl', '--col-4xl'],
  offset: ['--offset-1', '--offset-2', '--offset-3', '--offset-4', '--offset-5', '--offset-6'],
  layer: ['--z-row', '--z-sticky', '--z-map', '--z-tools', '--z-overlay', '--z-popover', '--z-dialog', '--z-command', '--z-toast'],
  duration: ['--dur-fast', '--dur-base', '--dur-slow', '--dur-long', '--dur-pulse', '--dur-cycle', '--dur-idle'],
  easing: ['--ease-standard', '--ease-out', '--ease-in-out', '--ease-linear'],
}

const FONT_STEPS = ['--font-11', '--font-12', '--font-13', '--font-14', '--font-17', '--font-22']
const FONT_ALIASES = [
  '--font-2xs',
  '--font-xs',
  '--font-s',
  '--font-m',
  '--font-base',
  '--font-l',
  '--font-xl',
  '--font-2xl',
  '--font-display',
]
const COLOUR = /^(#|rgb|hsl|color-mix)/

function block(selector: RegExp): Record<string, string> {
  const match = selector.exec(CSS)
  if (!match) {
    throw new Error(`selector not found: ${selector}`)
  }
  const start = match.index + match[0].length
  const body = CSS.slice(start, CSS.indexOf('}', start))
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

function resolve(name: string, values: Record<string, string>, seen = new Set<string>()): string {
  if (seen.has(name)) {
    throw new Error(`circular alias: ${name}`)
  }
  const value = values[name]
  if (value === undefined) {
    throw new Error(`missing token: ${name}`)
  }
  const next = new Set([...seen, name])
  return value.replace(/var\((--[\w-]+)\)/g, (_match, alias: string) => resolve(alias, values, next))
}

function references(value: string): string[] {
  return [...value.matchAll(/var\((--[\w-]+)\)/g)].map((match) => match[1])
}

function aliases(values: Record<string, string>): [string, string][] {
  return Object.entries(values).filter(([, value]) => references(value).length > 0)
}

describe('token groups', () => {
  it.each(Object.entries(GROUPS))('defines the %s group', (_group, names) => {
    for (const name of names) {
      expect(BASE[name], name).toBeDefined()
    }
  })

  it('keeps the colour themes complete', () => {
    expect(Object.keys(DARK).sort()).toEqual(Object.keys(LIGHT).sort())
    expect(Object.keys(LIGHT).some((name) => COLOUR.test(LIGHT[name]))).toBe(true)
  })

  it('keeps every group independent of the theme', () => {
    for (const names of Object.values(GROUPS)) {
      for (const name of names) {
        expect(LIGHT[name], name).toBeUndefined()
        expect(DARK[name], name).toBeUndefined()
      }
    }
  })
})

describe('font scale', () => {
  it('uses six whole pixel steps', () => {
    expect(FONT_STEPS).toHaveLength(6)
    for (const name of FONT_STEPS) {
      expect(resolve(name, BASE), name).toMatch(/^\d+px$/)
    }
  })

  it('keeps the old names as aliases of the new steps', () => {
    for (const name of FONT_ALIASES) {
      const steps = references(BASE[name])
      expect(steps.length, name).toBeGreaterThan(0)
      for (const step of steps) {
        expect(FONT_STEPS, name).toContain(step)
      }
      expect(resolve(name, BASE), name).not.toMatch(/var\(/)
    }
  })

  it('defines the interface font family', () => {
    expect(BASE['--font-family-ui']).toContain('IBM Plex Sans')
  })
})

describe('aliases', () => {
  it('resolves every alias to a concrete value', () => {
    for (const [name] of aliases(BASE)) {
      expect(resolve(name, BASE), name).not.toMatch(/^var\(/)
    }
  })
})

describe('hardcoded values', () => {
  it('keeps every size, layer and duration a token', () => {
    for (const name of [...Object.values(GROUPS).flat(), ...FONT_STEPS]) {
      const value = resolve(name, BASE)
      expect(value, name).not.toMatch(/#[0-9a-f]{3,8}|rgba?\(/i)
    }
  })

  it('uses milliseconds for durations', () => {
    for (const name of GROUPS.duration) {
      expect(resolve(name, BASE), name).toMatch(/^\d+ms$/)
    }
  })
})
