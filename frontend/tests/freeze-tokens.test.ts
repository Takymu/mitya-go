import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const files = [
  'styles.css',
  'components/PlanStorage.css',
  'components/TransportIcon.css',
  'components/SplitHandle.css',
  'components/Stage2Details.css',
  'components/MiniSchedule.css',
  'components/RouteTable.css',
  'components/PlaceCard.css',
  'components/ReviewSchedule.css',
  'components/SwitchConfirm.css',
  'components/PlanControl.css',
  'components/Toasts.css',
  'lists/lists.css',
  'day/day.css',
  'map/time-cursor.css',
  'tools/tools.css',
]

describe('freeze token regression', () => {
  it.each(files)('uses theme values in %s', (file) => {
    const css = readFileSync(new URL(`../src/${file}`, import.meta.url), 'utf8')
    const declarations = css.split('\n').filter((line) => !line.includes('@media') && !line.includes('@container') && !/--[\w-]+\s*:/.test(line))
    const values = declarations.join('\n').replace(/\bvar\([^)]*\)/g, '').replace(/(?<![\w.])(?:0|1)px\b/g, '')
    expect(values).not.toMatch(/(?<![\w.])\d+(?:\.\d+)?px\b/)
  })

  it('keeps numeric feedback buttons at least 24px wide', () => {
    const css = readFileSync(new URL('../src/components/Stage2Details.css', import.meta.url), 'utf8')
    const tokens = readFileSync(new URL('../src/theme/tokens.css', import.meta.url), 'utf8')
    const button = css.match(/\.rating-stars button\s*\{([^}]*)\}/)?.[1] ?? ''
    const rowWidth = tokens.match(/--row-l:\s*(\d+(?:\.\d+)?)px/)?.[1]

    expect(button).toMatch(/min-width:\s*var\(--row-l\)/)
    expect(Number(rowWidth)).toBeGreaterThanOrEqual(24)
  })
})
