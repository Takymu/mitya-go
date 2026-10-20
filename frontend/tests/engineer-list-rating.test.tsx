// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { CandidateRating } from '../src/components/CandidateRating'
import { fetchCandidates, type KernelCandidate } from '../src/components/useJobCandidates'
import { fixture } from '../src/data/fixture-transport'
import { kernelDisplay } from '../src/data/kernel-display'
import { NO_FILTER } from '../src/engineer-filter'
import { setLang } from '../src/i18n/i18n'
import * as kernelClient from '../src/kernel/client'
import type { PluginStatus } from '../src/kernel/types'
import { kernelOf } from '../src/kernel/useKernel'
import { EngineerList } from '../src/lists/EngineerList'
import { SlotContextProvider } from '../src/slots/Slot'
import type { Plan } from '../src/types'

const rating = { score: 3.397436, count: 73, tier: 'lower', reviews: [] }
const noop = () => undefined
const kernel = kernelOf({ state: 'on', plugins: [{ enabled: true, manifest: { id: 'rating' } } as PluginStatus] })
let root: Root
let host: HTMLDivElement

function list(plan: Plan) {
  const { scenario } = kernelDisplay(fixture('kernel.plan'), null)!
  scenario.engineers = [{ ...scenario.engineers[0], id: 'S-LEAD', name: 'S-LEAD', reserve: false, rating_count: 0, rating_score: undefined, rating_tier: undefined }]
  const value = { dayId: plan.scenario_id, planId: plan.id, planVersion: 1, selection: { orders: [], engineers: [] }, at: null, workspace: 'planning' as const }
  return <SlotContextProvider value={value} kernel={kernel}><EngineerList scenario={scenario} plan={plan} liveRoutes={null} selected="S-LEAD" selectedOrder={null} onSelect={noop} onSelectOrder={noop} simStates={null} unavailable={new Set()} group={null} onGoToPlace={noop} filter={NO_FILTER} onFilter={noop} onHover={noop} expandSelected={plan.params.travel_model === 'kernel'} /></SlotContextProvider>
}

beforeEach(() => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  setLang('ru')
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
})

afterEach(async () => {
  await act(async () => root.unmount())
  host.remove()
  vi.restoreAllMocks()
})

describe('engineer list rating', () => {
  it('shows the computed kernel rating in the list, inspector and candidates despite empty engineer fields', async () => {
    const { plan } = kernelDisplay(fixture('kernel.plan'), null)!
    plan.params.plugins = [...plan.params.plugins!, 'rating']
    const candidate: KernelCandidate = {
      engineer_id: 'S-LEAD', feasible: true, reason: null, cause: null, position: 0,
      arrive: 600, start: 600, added_m: 0, donor_removed_m: 0, total_delta_m: 0,
      shifted: [], preview: {}, rating,
    }
    const query = vi.spyOn(kernelClient, 'query').mockImplementation(async <T,>(name: string) => (name === 'reachability.candidates' ? [candidate] : rating) as T)
    const candidates = await fetchCandidates(plan.id, 'V-045')
    expect(candidates.state).toBe('ready')
    if (candidates.state !== 'ready') {
      throw new Error('Candidates did not load')
    }

    await act(async () => root.render(<>{list(plan)}<CandidateRating rating={candidates.rows[0].rating} /></>))

    const line = 'Оценка 3.39 · 73 отзыва · базовый'
    expect(host.querySelector('.eng-row')!.textContent).toContain(line)
    expect(host.querySelector('.eng-row')!.textContent).not.toContain('нет отзывов')
    expect(host.querySelector('.engineer-reviews > summary')!.textContent).toBe(line)
    expect(host.querySelector('.cand-rating')!.textContent).toBe(line)
    expect(query).toHaveBeenCalledWith('rating.engineer', { day_id: plan.scenario_id, plan_id: plan.id, engineer_id: 'S-LEAD' })
    expect(query.mock.calls.filter(([name]) => name === 'rating.engineer')).toHaveLength(2)

    await act(async () => root.render(<>{list(plan)}<CandidateRating rating={candidates.rows[0].rating} /></>))

    expect(query.mock.calls.filter(([name]) => name === 'rating.engineer')).toHaveLength(2)
  })

  it('keeps the legacy list rating from engineer fields', async () => {
    const { plan } = kernelDisplay(fixture('kernel.plan'), null)!
    const query = vi.spyOn(kernelClient, 'query')
    const legacy = { ...plan, params: { ...plan.params, travel_model: 'haversine' } }

    await act(async () => root.render(<div>{list(legacy)}</div>))

    expect(host.querySelector('.eng-row')!.textContent).toContain('нет отзывов')
    expect(query).not.toHaveBeenCalled()
  })
})
