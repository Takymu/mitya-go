import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const css = readFileSync(new URL('../src/analysis/compare/compare.css', import.meta.url), 'utf8')

describe('engineer comparison metrics', () => {
  it('reserves the metric names and constrains both plan columns', () => {
    const rule = css.match(/\.cf-facts-pair\s*\{([^}]+)\}/)?.[1]

    expect(rule).toMatch(/grid-template-columns:\s*max-content\s+repeat\(2,\s*minmax\(0,\s*1fr\)\)/)
  })
})
