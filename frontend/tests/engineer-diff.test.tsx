// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, describe, expect, it, vi } from 'vitest'

import { CompareFlow } from '../src/analysis/compare/CompareFlow'
import { buildFlowModel, diffLinks } from '../src/analysis/compare/flow'
import { shownPair } from '../src/analysis/PlanPicker'
import type { Plan, Scenario } from '../src/types'
import { BASELINE } from '../src/useComparedPlans'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const engineers = Array.from({ length: 500 }, (_, index) => ({ id: `E${String(index).padStart(3, '0')}`, name: `Инженер с длинным именем ${index}` }))
const scenario = { engineers, orders: [] } as unknown as Scenario
function makePlan(id: string, moved = false): Plan {
  return {
    id,
    routes: engineers.map((engineer, index) => ({
      engineer_id: engineer.id,
      work_min: 30,
      travel_min: 10,
      stops: [{ order_id: `O${moved && index < 2 ? 1 - index : index}`, seq: 1, start: '10:00', finish: '10:30' }],
      distance_km: 1,
      end_time: '10:30',
    })),
    unassigned: [],
    metrics: { urgent_assigned: 0, assigned: moved ? 501 : 500, orders_total: 500, engineers_used: 500, engineers_total: 500, distance_total_km: 500, distance_by_engineer: {} },
  } as unknown as Plan
}
const before = makePlan('before')
const after = makePlan('after', true)
let root: Root | null = null
let host: HTMLElement | null = null
function mount(currentBefore = before, currentAfter = after) {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  const onSelectEngineers = vi.fn()
  act(() => root!.render(<CompareFlow before={currentBefore} after={currentAfter} scenario={scenario} beforeLabel="Базовый" afterLabel="Новый" selectedOrder={null} onSelectOrder={() => undefined} onSelectEngineers={onSelectEngineers} />))
  return { box: host, onSelectEngineers }
}
afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
})

describe('engineer diff model', () => {
  it('groups 500 engineers without dropping counts, minutes or changed-only filtering', () => {
    const model = buildFlowModel(before, after, scenario)
    const changed = diffLinks(model, false, { from: null, to: null })
    expect(changed).toHaveLength(2)
    expect(changed[0]).toMatchObject({ from: 'E000', to: 'E001', beforeMin: 30, afterMin: 30, orders: ['O0'], changed: true })
    expect(diffLinks(model, true, { from: null, to: null })).toHaveLength(500)
    expect(diffLinks(model, false, { from: 'E000', to: null })).toHaveLength(1)
    expect(diffLinks(model, false, { from: 'E000', to: 'E001' })).toHaveLength(1)
  })

  it('keeps a sequence change in context without presenting it as a transfer', () => {
    const shifted = makePlan('shifted')
    shifted.routes[0].stops[0].seq = 2
    const model = buildFlowModel(before, shifted, scenario)
    expect(diffLinks(model, false, { from: null, to: null })).toEqual([])
    expect(diffLinks(model, true, { from: 'E000', to: null })).toMatchObject([{ from: 'E000', to: 'E000', changed: true }])
  })

  it('keeps idle engineers selectable when Show all is enabled', () => {
    const empty = { ...before, routes: [] }
    const model = buildFlowModel(empty, empty, scenario)
    expect(diffLinks(model, false, { from: null, to: null })).toHaveLength(0)
    expect(diffLinks(model, true, { from: null, to: null })).toHaveLength(500)
    expect(diffLinks(model, true, { from: 'E000', to: null })).toMatchObject([{ from: 'E000', to: 'E000', orders: [] }])
  })

  it('defaults to base A and new B for ordinary and proposal comparisons', () => {
    expect(shownPair({ a: null, b: null }, 'current', null)).toEqual({ a: BASELINE, b: 'current' })
    expect(shownPair({ a: null, b: null }, 'current', 'proposal')).toEqual({ a: 'current', b: 'proposal' })
    expect(shownPair({ a: 'chosen-a', b: 'chosen-b' }, 'current', null)).toEqual({ a: 'chosen-a', b: 'chosen-b' })
  })
})

describe('D1-D8 engineer comparison', () => {
  it('D1 renders engineers on both sides with a selectable link', () => {
    const { box } = mount()
    expect(box.querySelector('[data-side="source"][data-engineer="E000"]')).not.toBeNull()
    expect(box.querySelector('[data-side="target"][data-engineer="E001"]')).not.toBeNull()
    expect(box.querySelector('.cf-diff-link')?.textContent).toContain('Инженер с длинным именем 0')
  })

  it('D2 hides unrelated engineers on single and pair selection, and retains Show all as a filter', () => {
    const { box, onSelectEngineers } = mount()
    expect(box.querySelectorAll('.cf-diff-row')).toHaveLength(2)
    act(() => box.querySelector<HTMLButtonElement>('[data-side="source"][data-engineer="E000"]')!.click())
    expect(box.querySelectorAll('.cf-diff-row')).toHaveLength(1)
    expect(box.querySelector('[data-side="target"][data-engineer="E000"]')).toBeNull()
    act(() => box.querySelector<HTMLButtonElement>('.cf-diff-link')!.click())
    expect(box.querySelectorAll('.cf-diff-row')).toHaveLength(1)
    expect(onSelectEngineers).toHaveBeenLastCalledWith(['E000', 'E001'])
    expect(box.querySelector('.cf-pair-detail')).not.toBeNull()
    act(() => box.querySelector<HTMLButtonElement>('.cf-filters button')!.click())
    act(() => box.querySelector<HTMLInputElement>('.cf-show-all input')!.click())
    expect(box.querySelectorAll('.cf-diff-row')).toHaveLength(25)
  })

  it('D3 shows A before B and signed differences from A to B', () => {
    const { box } = mount()
    const labels = [...box.querySelectorAll('.cf-diff-head h3')].map((label) => label.textContent)
    expect(labels).toEqual(['A - было: Базовый', 'B - стало: Новый'])
    expect(box.querySelector('.cf-summary-row:nth-child(2) .cf-summary-delta')?.textContent).toBe('+1')
    expect(box.querySelector('.cf-summary-row:nth-child(2)')?.classList.contains('better')).toBe(true)
  })

  it('D4 keeps long engineer names available in visible text and hover titles', () => {
    const { box } = mount()
    const label = box.querySelector<HTMLButtonElement>('.cf-diff-engineer')!
    expect(label.querySelector('.cf-diff-name')?.textContent).toBe(engineers[0].name)
    expect(label.title).toBe(engineers[0].name)
  })

  it('D5 exposes counts without unchanged minute pairs or a middle orders column', () => {
    const { box } = mount()
    expect(box.querySelector('.cf-orders-col')).toBeNull()
    expect(box.querySelector('.cf-diff-link')?.textContent).toContain('1 заявка')
    expect(box.querySelector('.cf-diff-link')?.textContent).not.toContain('30 → 30 мин')
    expect(box.querySelector('.cf-diff-facts')?.textContent).toContain('1 заявка · 30 мин работы')
  })

  it('D6 paginates 500 engineers and keeps the last page reachable', () => {
    const { box } = mount()
    act(() => box.querySelector<HTMLInputElement>('.cf-show-all input')!.click())
    expect(box.querySelectorAll('.cf-diff-row')).toHaveLength(25)
    for (let page = 1; page < 20; page += 1) {
      act(() => box.querySelector<HTMLButtonElement>('.cf-diff-pages button:last-child')!.click())
    }
    expect(box.querySelector('[data-engineer="E499"]')).not.toBeNull()
    expect(box.querySelectorAll('.cf-diff-row')).toHaveLength(25)
    expect(box.querySelector<HTMLButtonElement>('.cf-diff-pages button:last-child')!.disabled).toBe(true)
  })

  it('D7 removes the order number search from Analysis comparison', () => {
    const { box } = mount()
    expect(box.querySelector('input[type="search"]')).toBeNull()
  })

  it('D8 uses the same from-A-to-B direction for filter, header and pair facts', () => {
    const { box } = mount()
    expect([...box.querySelectorAll('.cf-filters > span, .cf-diff-head > span')].map((label) => label.textContent)).toEqual(['Из A в B', 'Из A в B'])
    act(() => box.querySelector<HTMLButtonElement>('.cf-diff-link')!.click())
    expect(box.querySelector('.cf-pair-detail')?.textContent).toContain('A - было: Базовый')
    expect(box.querySelector('.cf-pair-detail')?.textContent).toContain('B - стало: Новый')
  })

  it('R2 shows changed minutes on a genuine transfer', () => {
    const longer = structuredClone(after)
    longer.routes[0].stops[0].finish = '10:40'
    const { box } = mount(before, longer)
    const row = box.querySelector('[data-side="source"][data-engineer="E001"]')!.closest('.cf-diff-row')!
    expect(row.querySelector('.cf-diff-link')?.textContent).toContain('30 → 40 мин')
    expect(box.querySelector('.cf-diff-link')?.textContent).not.toContain('30 → 30 мин')
  })

  it('R2 excludes unchanged, shifted and reordered self rows from transfers and preserves their context', () => {
    const source = structuredClone(before)
    const target = structuredClone(after)
    const retained = { ...source.routes[0].stops[0], order_id: 'retained', seq: 2 }
    source.routes[0].stops.push(retained)
    target.routes[0].stops.push({ ...retained })
    target.routes[2].stops[0].start = '10:20'
    target.routes[2].stops[0].finish = '10:50'
    target.routes[3].stops[0].seq = 2
    const { box } = mount(source, target)
    const rows = [...box.querySelectorAll('.cf-diff-row')]
    expect(rows).toHaveLength(2)
    for (const row of rows) {
      expect(row.querySelector('[data-side="source"]')?.getAttribute('data-engineer')).not.toBe(row.querySelector('[data-side="target"]')?.getAttribute('data-engineer'))
    }
    act(() => box.querySelector<HTMLInputElement>('.cf-show-all input')!.click())
    const kept = box.querySelector('[data-side="source"][data-engineer="E002"]')!.closest('.cf-diff-row')!
    expect(kept.classList.contains('kept')).toBe(true)
    expect(kept.querySelector('.cf-diff-link')?.textContent).toContain('было и стало')
    expect(box.querySelector('.cf-diff-row.shifted')).toBeNull()
    expect([...box.querySelectorAll('.cf-diff-sign')].some((sign) => sign.textContent === '~')).toBe(false)
    act(() => kept.querySelector<HTMLButtonElement>('.cf-diff-link')!.click())
    expect(box.querySelector('.cf-pair-detail')?.textContent).toContain('10:00')
    expect(box.querySelector('.cf-pair-detail')?.textContent).toContain('10:20')
  })
})
