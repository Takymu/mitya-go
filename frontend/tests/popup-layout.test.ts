import { readFileSync } from 'node:fs'
import { describe, expect, it } from 'vitest'

const CSS = readFileSync(new URL('../src/order-card.css', import.meta.url), 'utf8')

describe('map popup layout', () => {
  it('starts a scrolled popup below the close button so the scroll bar never runs under it', () => {
    expect(CSS).toMatch(/\.order-popup \.leaflet-popup-content\.leaflet-popup-scrolled\s*\{[^}]*margin-top:\s*calc\(var\(--offset-4\) \+ var\(--control-s\)\)/)
  })
})
