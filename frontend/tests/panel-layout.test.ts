import { describe, expect, it } from 'vitest'

import { clampWidth, defaultPanel, PANEL_LIMITS, readPanel, writePanel } from '../src/shell/usePanelLayout'

const WIDE = 1920

function memoryStore() {
  const items = new Map<string, string>()
  return {
    getItem: (key: string) => items.get(key) ?? null,
    setItem: (key: string, value: string) => {
      items.set(key, value)
    },
    items,
  }
}

describe('panel widths', () => {
  it('keeps each side within its limits', () => {
    expect(clampWidth('left', 10)).toBe(PANEL_LIMITS.left.min)
    expect(clampWidth('left', 10_000)).toBe(PANEL_LIMITS.left.max)
    expect(clampWidth('right', 400.4)).toBe(400)
    expect(clampWidth('right', Number.NaN)).toBe(PANEL_LIMITS.right.initial)
  })

  it('keeps collapsed state and widths across a reload, per workspace', () => {
    const store = memoryStore()
    writePanel(store, 'left', 'planning', { open: false, width: 320 })
    writePanel(store, 'left', 'day', { open: true, width: 300 })
    writePanel(store, 'right', 'planning', { open: true, width: 480 })

    expect(readPanel(store, 'left', 'planning', WIDE)).toEqual({ open: false, width: 320 })
    expect(readPanel(store, 'left', 'day', WIDE)).toEqual({ open: true, width: 300 })
    expect(readPanel(store, 'right', 'planning', WIDE)).toEqual({ open: true, width: 480 })
    expect([...store.items.keys()].sort()).toEqual(['layout:left:day', 'layout:left:planning', 'layout:right:planning'])
  })

  it('opens the left panel by default only in planning', () => {
    expect(defaultPanel('left', 'planning', WIDE).open).toBe(true)
    expect(defaultPanel('left', 'day', WIDE).open).toBe(false)
    expect(defaultPanel('left', 'analysis', WIDE).open).toBe(false)
    expect(defaultPanel('right', 'day', WIDE).open).toBe(true)
  })

  it('starts the left panel narrower on screens below 1366 px', () => {
    expect(defaultPanel('left', 'planning', 1280).width).toBe(220)
    expect(defaultPanel('left', 'planning', 1366).width).toBe(PANEL_LIMITS.left.initial)
    expect(defaultPanel('right', 'planning', 1280).width).toBe(PANEL_LIMITS.right.initial)
  })

  it('clamps stored widths and ignores damaged records', () => {
    const store = memoryStore()
    store.setItem('layout:left:planning', JSON.stringify({ open: true, width: 5000 }))
    store.setItem('layout:right:planning', '{not json')

    expect(readPanel(store, 'left', 'planning', WIDE).width).toBe(PANEL_LIMITS.left.max)
    expect(readPanel(store, 'right', 'planning', WIDE)).toEqual(defaultPanel('right', 'planning', WIDE))
  })

  it('falls back to defaults when storage throws', () => {
    const broken = {
      getItem: () => {
        throw new Error('blocked')
      },
      setItem: () => {
        throw new Error('blocked')
      },
    }

    expect(readPanel(broken, 'left', 'day', WIDE)).toEqual(defaultPanel('left', 'day', WIDE))
    expect(() => writePanel(broken, 'left', 'day', defaultPanel('left', 'day', WIDE))).not.toThrow()
  })

  it('resets to the initial width on a double click', () => {
    expect(defaultPanel('left', 'planning', WIDE).width).toBe(PANEL_LIMITS.left.initial)
    expect(defaultPanel('right', 'planning', WIDE)).toEqual({ open: true, width: PANEL_LIMITS.right.initial })
  })
})
