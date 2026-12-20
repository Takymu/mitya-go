// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import { FlowAlluvial } from '../src/analysis/compare/FlowAlluvial'
import type { FlowModel } from '../src/analysis/compare/flow'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
let host: HTMLDivElement | null = null

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
})

it('exposes ribbon buttons in a named group and preserves click, Enter and Space selection', () => {
  const model = {
    rows: ['E1', 'E2'],
    sourceCount: { E1: 1 },
    targetCount: { E2: 1 },
    bands: [{ from: 'E1', to: 'E2', orders: ['O1'] }],
  } as unknown as FlowModel
  const onPair = vi.fn()
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  act(() => root!.render(<FlowAlluvial model={model} engineers={[]} pair={{ from: null, to: null }} focusOrder={null} beforeLabel="Before" afterLabel="After" onPair={onPair} />))

  const graph = host.querySelector('svg')!
  expect(graph.getAttribute('role')).toBe('group')
  expect(graph.getAttribute('aria-label')).toBeTruthy()
  const ribbon = graph.querySelector<SVGPathElement>('[role="button"]')!
  expect(ribbon.getAttribute('tabindex')).toBe('0')
  expect(ribbon.getAttribute('aria-label')).toContain('E1')
  expect(ribbon.getAttribute('aria-label')).toContain('E2')
  act(() => ribbon.dispatchEvent(new MouseEvent('click', { bubbles: true })))
  for (const key of ['Enter', ' ']) {
    const event = new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true })
    act(() => ribbon.dispatchEvent(event))
    expect(event.defaultPrevented).toBe(true)
  }
  expect(onPair.mock.calls).toEqual(Array.from({ length: 3 }, () => [{ from: 'E1', to: 'E2' }]))
})
