// @vitest-environment jsdom
import { readFileSync } from 'node:fs'
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { FlowAlluvial } from '../src/analysis/compare/FlowAlluvial'
import type { FlowModel } from '../src/analysis/compare/flow'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const css = readFileSync('src/analysis/compare/compare.css', 'utf8')
const tokens = Object.fromEntries([...readFileSync('src/theme/tokens.css', 'utf8').matchAll(/(--space-\d+):\s*([^;]+);/g)].map((match) => [match[1], match[2]]))
const rows = Array.from({ length: 20 }, (_, index) => `E${index}`)
const counts = Object.fromEntries(rows.map((id) => [id, 1]))
const model = { rows, sourceCount: counts, targetCount: counts, bands: [] } as unknown as FlowModel
let root: Root | null = null
let host: HTMLDivElement | null = null
let style: HTMLStyleElement | null = null

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  style?.remove()
  vi.restoreAllMocks()
})

describe('flow label targets', () => {
  it.each([300, 600])('keeps targets separated and scrollable at %i px panel height', (height) => {
    vi.spyOn(HTMLElement.prototype, 'clientHeight', 'get').mockReturnValue(height)
    vi.spyOn(HTMLElement.prototype, 'clientWidth', 'get').mockReturnValue(720)
    style = document.createElement('style')
    style.textContent = css.slice(css.indexOf('.cf-flow-scroll {'), css.indexOf('.cf-orders-scroll,')).replace(/var\((--space-\d+)\)/g, (_match, token: string) => tokens[token])
    document.head.append(style)
    host = document.createElement('div')
    document.body.append(host)
    root = createRoot(host)
    act(() => root!.render(<FlowAlluvial model={model} engineers={[]} pair={{ from: null, to: null }} focusOrder={null} beforeLabel="Before" afterLabel="After" onPair={() => undefined} />))

    expect(host.querySelector('.cf-flow-scroll')!.classList.contains('compact')).toBe(height === 300)
    const labels = [...host.querySelectorAll<HTMLElement>('.cf-label.source')]
    for (const label of labels) {
      expect(getComputedStyle(label).height).toBe('24px')
      expect(parseFloat(label.style.width)).toBeGreaterThanOrEqual(24)
    }
    const tops = labels.map((label) => parseFloat(label.parentElement!.style.top))
    for (let index = 1; index < tops.length; index += 1) {
      expect(tops[index] - tops[index - 1]).toBeGreaterThanOrEqual(24)
    }
    const body = host.querySelector<HTMLElement>('.cf-flow-body')!
    expect(parseFloat(body.style.height)).toBeGreaterThanOrEqual(tops.at(-1)! + 24)
    expect(getComputedStyle(host.querySelector('.cf-flow-scroll')!).overflow).toBe('auto')
    if (height === 300) {
      expect(parseFloat(body.style.height)).toBeGreaterThan(height)
    }
  })
})
