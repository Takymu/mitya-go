// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import App from '../src/App'
import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { DataContext } from '../src/data/hooks'
import { kernelDisplay } from '../src/data/kernel-display'
import { createDataStore, type Transport } from '../src/data/store'
import { setDayMode } from '../src/day/day-mode'
import { RecoveryDecision } from '../src/day/DayPanel'
import type { EventReview } from '../src/derive'
import { KernelError } from '../src/kernel/client'
import type { PluginStatus } from '../src/kernel/types'
import { takeRecoveryRequest } from '../src/plugins/recommendations/affected'
import type { SlotProps } from '../src/slots/types'
import * as eventReview from '../src/useEventReview'
import { planChanges } from '../src/variant-diff'
import fieldPlugins from './fixtures/kernel/field-events-plugins.json'

vi.mock('../src/components/MapView', () => ({ MapView: () => null }))
vi.mock('../src/plugins/recommendations/RecoveryPanel', () => ({
  RecoveryPanel: ({ dayId, planId }: SlotProps) => <div data-recovery-day={dayId} data-recovery-plan={planId}><RecoveryDecision /></div>,
}))

const DAY_ID = 'day-kernel-0102'

let root: Root | null = null
let host: HTMLElement | null = null
let statuses: PluginStatus[] = []

const recommendation = {
  enabled: true,
  manifest: { id: 'recommendations', frontend: true, provides: [] },
} as unknown as PluginStatus

function pendingReview(chosen = 'p-0101'): EventReview {
  const { plan, scenario } = kernelDisplay(fixture('kernel.plan'), null)!
  return {
    chosen,
    record: {
      before: plan,
      after: plan,
      event: { type: 'engineer_unavailable', time: '14:00', engineer_id: scenario.engineers[0].id },
      changes: { changed: [], added: [], removed: [], frozen: [], routes: [], lateWindowStops: [] },
      diff: { metrics_before: plan.metrics, metrics_after: plan.metrics, changed: [], added: [], removed: [], newly_assigned: [], newly_unassigned: [], routes_changed: [] },
    },
    scenario,
    variants: [],
    dropsByPlan: {},
    changesByPlan: { [chosen]: planChanges(plan, plan) },
    decide: vi.fn(),
    onChoose: vi.fn(),
    onPreview: vi.fn(),
    previewed: plan.id,
  } as unknown as EventReview
}

function mockReview(review: EventReview | null) {
  vi.spyOn(eventReview, 'useEventReview').mockReturnValue({
    review,
    reviewRef: { current: review },
    shownId: review?.record.after.id ?? null,
    details: false,
    setDetails: vi.fn(),
    ask: vi.fn(),
    close: vi.fn(),
  })
}

function json(body: unknown, status = 200): Response {
  return { ok: status < 400, status, json: async () => body } as Response
}

function strictTransport(): Transport {
  const base = fixtureTransport()
  return fixtureTransport({ query: async (name, args = {}) => {
    if (args.day_id !== undefined && args.day_id !== DAY_ID) {
      throw new KernelError(404)
    }
    if (args.plan_id !== undefined && args.plan_id !== null && args.plan_id !== 'p-0101' && args.plan_id !== 'p-0102') {
      throw new KernelError(404)
    }
    if (name === 'kernel.tree') {
      const tree = fixture('kernel.tree')
      for (const folder of tree.folders) {
        for (const node of folder.days) {
          if (node.day.id === 'demo') {
            node.day.id = DAY_ID
            for (const row of node.plans) {
              row.plan.day_id = DAY_ID
            }
          }
        }
      }
      return tree as never
    }
    if (name === 'kernel.plan') {
      const view = fixture('kernel.plan')
      view.day.id = DAY_ID
      view.plan!.day_id = DAY_ID
      view.plan!.id = args.plan_id as string ?? 'p-0102'
      return view as never
    }
    if (name === 'kernel.day') {
      const view = fixture('kernel.day')
      view.day_id = DAY_ID
      return view as never
    }
    return base.query(name, args)
  } })
}

async function mount(): Promise<void> {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => root!.render(<DataContext.Provider value={createDataStore(strictTransport())}><App /></DataContext.Provider>))
  await settle()
}

async function settle() {
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0))
  })
}

async function click(selector: string) {
  const button = host?.querySelector<HTMLButtonElement>(selector)
  expect(button).not.toBeNull()
  await act(async () => button!.click())
  await settle()
}

beforeEach(() => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  window.history.replaceState(null, '', '/?day=demo&plan=p-0102')
  localStorage.clear()
  localStorage.setItem('workspace', 'day')
  statuses = [recommendation]
  setDayMode('simulation')
  takeRecoveryRequest()
  vi.stubGlobal('ResizeObserver', class { observe() {} unobserve() {} disconnect() {} })
  vi.stubGlobal('matchMedia', () => ({ matches: false, addEventListener() {}, removeEventListener() {} }))
  vi.stubGlobal('fetch', vi.fn(async (input: RequestInfo | URL) => {
    const url = String(input)
    if (url === '/api/scenarios' || url.startsWith('/api/saved')) {
      return json([])
    }
    if (url.startsWith('/api/plugins')) {
      return json(statuses)
    }
    if (url.startsWith('/api/i18n/')) {
      return json({})
    }
    if (url.startsWith('/api/plans/current')) {
      return json(null)
    }
    return json({}, 404)
  }))
})

afterEach(async () => {
  await act(async () => root?.unmount())
  host?.remove()
  root = null
  host = null
  setDayMode('simulation')
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

describe('recovery navigation', () => {
  it('opens the chosen kernel review context and keeps its pending decision actionable', async () => {
    const review = pendingReview()
    mockReview(review)
    await mount()
    vi.mocked(review.decide).mockClear()
    await click('#ls-tab-events')
    await click('.dy-recovery')

    expect(host?.querySelector('[data-recovery-day]')?.getAttribute('data-recovery-day')).toBe(DAY_ID)
    expect(host?.querySelector('[data-recovery-plan]')?.getAttribute('data-recovery-plan')).toBe('p-0101')
    expect(host?.querySelector('[data-recovery-plan] .dy-decision')).not.toBeNull()
    expect(review.decide).not.toHaveBeenCalled()
    expect(window.location.search).toContain('plan=p-0102')

    await click('[data-recovery-plan] .dy-decision-actions > button.primary')
    expect(review.decide).toHaveBeenCalledWith(true)
  })

  it('hides recovery for reviewed legacy ids even when the current plan has the contribution', async () => {
    mockReview(pendingReview('legacy-event-plan'))
    await mount()
    await click('#ls-tab-events')

    expect(host?.querySelector('.dy-decision')).not.toBeNull()
    expect(host?.querySelector('.dy-recovery')).toBeNull()
  })

  it('hides recovery when no enabled frontend contribution is available', async () => {
    statuses = []
    mockReview(pendingReview())
    await mount()
    await click('#ls-tab-events')

    expect(host?.querySelector('.dy-recovery')).toBeNull()
  })

  it('opens recovery from Real mode using the active kernel day and plan', async () => {
    statuses = [...fieldPlugins as unknown as PluginStatus[], recommendation]
    setDayMode('execution')
    mockReview(null)
    await mount()
    await click('#ls-tab-events')
    await click('.dy-recovery')

    expect(host?.querySelector('[data-recovery-day]')?.getAttribute('data-recovery-day')).toBe(DAY_ID)
    expect(host?.querySelector('[data-recovery-plan]')?.getAttribute('data-recovery-plan')).toBe('p-0102')
  })
})
