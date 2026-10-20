// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import { fixture } from '../src/data/fixture-transport'
import { PlanRow } from '../src/tree/PlanRow'
import { fromKernelTree, type TreePlan } from '../src/tree/project-tree'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let root: Root | null = null
let host: HTMLElement | null = null

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
})

function draw(patch: Partial<TreePlan> = {}, locked = false) {
  const plan = { ...fromKernelTree(fixture('kernel.tree'))[0].plans[0], stale: true, ...patch }
  const onSelect = vi.fn()
  const onRecompute = vi.fn()
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  act(() => root!.render(<PlanRow plan={plan} current={false} locked={locked} openTotal={null} onOpen={() => undefined} onHover={() => undefined} onCompare={null} onSelect={onSelect} onRecompute={onRecompute} />))
  return { onSelect, onRecompute }
}

it('marks stale plans, removes acceptance and exposes the reason on recompute', () => {
  const { onRecompute, onSelect } = draw({ staleReason: { key: 'ui.tree.plan.needs-recompute', params: {} } })
  expect(host!.textContent).toContain('Устарел')
  expect(host!.querySelector('[aria-label="Принять план на этот день"]')).toBeNull()
  const button = host!.querySelector<HTMLButtonElement>('[aria-label="Пересчитать"]')!
  expect(button.title).toContain('Требует пересчёта')
  act(() => button.click())
  expect(onRecompute).toHaveBeenCalledOnce()
  expect(onSelect).not.toHaveBeenCalled()
})

it('keeps manually edited stale rows visible with a recompute mark and locks the action while busy', () => {
  const { onRecompute } = draw({ edited: true }, true)
  expect(host!.textContent).toContain('Требует пересчёта')
  const button = host!.querySelector<HTMLButtonElement>('[aria-label="Пересчитать"]')!
  expect(button.disabled).toBe(true)
  act(() => button.click())
  expect(onRecompute).not.toHaveBeenCalled()
})

it('keeps acceptance available for a fresh variant', () => {
  draw({ stale: false })
  expect(host!.querySelector('[aria-label="Принять план на этот день"]')).not.toBeNull()
  expect(host!.querySelector('[aria-label="Пересчитать"]')).toBeNull()
})
