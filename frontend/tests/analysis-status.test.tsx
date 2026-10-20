// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { describe, expect, it, vi } from 'vitest'

import { shortVerdictText, verdictText } from '../src/analysis/verdict'
import { comparePair } from '../src/derive'
import { setLang, tr } from '../src/i18n/i18n'
import { EditorContext, type EditorContextValue } from '../src/shell/editor-context'
import { WorkspaceSwitcher, workspaceStatus } from '../src/shell/WorkspaceSwitcher'
import type { Metrics } from '../src/types'

vi.mock('../src/data/hooks', () => ({
  usePlanTree: () => ({ data: { folders: [{ days: [{ plans: [
    { plan: { id: 'plan-a', name: 'План 12:44' } },
    { plan: { id: 'plan-b', name: 'Ровная загрузка' } },
  ] }] }] } }),
}))

const metrics = {
  urgent_assigned: 1,
  assigned: 5,
  engineers_used: 4,
  distance_total_km: 100,
} as Metrics

describe('analysis tab verdict', () => {
  it.each([
    [{ urgent_assigned: 2, assigned: 2, engineers_used: 6, distance_total_km: 200 }, 'Б лучше · +1 авария'],
    [{ assigned: 2, engineers_used: 2, distance_total_km: 88 }, 'А лучше · +3 заявки'],
    [{ engineers_used: 2, distance_total_km: 200 }, 'Б лучше · −2 инженера'],
    [{ distance_total_km: 88 }, 'Б лучше · −12 км'],
    [{}, 'А = Б'],
  ])('shows the deciding tier for %j', (changes, expected) => {
    setLang('ru')
    const comparison = comparePair(metrics, { ...metrics, ...changes })

    expect(shortVerdictText(tr, comparison)).toBe(expected)
    expect(verdictText(tr, comparison)).toContain(comparison.winner === 'a' ? 'А' : comparison.winner === 'b' ? 'Б' : 'А и Б')
  })

  it('renders cached metrics with full accessible verdict and both plan names', () => {
    ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
    setLang('ru')
    const request = vi.fn()
    const a = { ...metrics, assigned: 2 }
    const editor = {
      workspace: 'planning',
      setWorkspace: vi.fn(),
      kernel: { plugins: [] },
      kernelDay: false,
      plan: { id: 'plan-b', metrics },
      review: null,
      sim: { clock: 0, playing: false, range: [480, 1320] },
      simTouched: false,
      analysisPair: { a: 'plan-a', b: 'plan-b' },
      compared: { byId: {
        'plan-a': { optimized: { id: 'plan-a', metrics: a }, baseline: null, scenario: {} },
        'plan-b': { optimized: { id: 'plan-b', metrics }, baseline: null, scenario: {} },
      }, request },
      variants: [],
      mine: null,
    } as unknown as EditorContextValue
    const host = document.createElement('div')
    document.body.append(host)
    const root: Root = createRoot(host)

    act(() => root.render(<EditorContext.Provider value={editor}><WorkspaceSwitcher /></EditorContext.Provider>))
    const tab = [...host.querySelectorAll<HTMLButtonElement>('button')].find((button) => button.textContent?.includes('Анализ'))!
    expect(tab.querySelector('.sh-ws-status')?.textContent).toBe('Б лучше · +3 заявки')
    expect(tab.title).toContain('Б лучше: в плане на 3 заявки больше. План 12:44 → Ровная загрузка')
    expect(tab.getAttribute('aria-label')).toBe(tab.title)
    expect(tab.querySelector('.sh-ws-status')?.getAttribute('aria-hidden')).toBe('true')
    expect(request).not.toHaveBeenCalled()

    act(() => root.unmount())
    host.remove()
  })

  it('offers B after a loaded pair has no baseline side', () => {
    setLang('ru')
    const editor = {
      plan: { id: 'plan-b', metrics },
      review: null,
      sim: { clock: 0, playing: false, range: [480, 1320] },
      simTouched: false,
      analysisPair: { a: null, b: null },
      compared: { byId: { 'plan-b': { optimized: { id: 'plan-b', metrics }, baseline: null, scenario: {} } } },
    } as unknown as EditorContextValue

    expect(workspaceStatus('analysis', editor, tr).text).toBe('выберите Б')
  })
})
