// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useDecisionShown, setDayMode } from '../src/day/day-mode'
import type { EventReview } from '../src/derive'
import { setLang } from '../src/i18n/i18n'
import { useEditor, type EditorContextValue } from '../src/shell/editor-context'
import { ProposalBar } from '../src/shell/ProposalBar'
import { workspaceStatus } from '../src/shell/WorkspaceSwitcher'
import type { PlanEvent } from '../src/types'

vi.mock('../src/day/day-mode', () => ({ useDecisionShown: vi.fn(() => false), setDayMode: vi.fn(), useDayMode: vi.fn() }))
vi.mock('../src/shell/editor-context', () => ({ useEditor: vi.fn() }))

const setWorkspace = vi.fn()
const openReviewDetails = vi.fn()
const before = { routes: [{ engineer_id: 'E-1', stops: [{ order_id: 'V-011' }] }] }
const after = { routes: [] }
const scenario = { orders: [], engineers: [] }

function review(event: PlanEvent): EventReview {
  return { record: { event, before, after }, scenario } as unknown as EventReview
}

const events: PlanEvent[] = [
  { type: 'urgent_order', time: '12:00', order: { id: 'V-011' } },
  { type: 'new_order', time: '12:00', order: { id: 'V-011' } },
  { type: 'cancel_order', time: '12:00', order_id: 'V-011' },
  { type: 'engineer_unavailable', time: '12:00', engineer_id: 'E-1' },
  { type: 'engineer_delayed', time: '12:00', engineer_id: 'E-1', minutes: 15 },
]

let host: HTMLDivElement
let root: Root
let currentReview: EventReview | null

function render() {
  vi.mocked(useEditor).mockReturnValue({ review: currentReview, workspace: 'planning', setWorkspace, openReviewDetails } as unknown as EditorContextValue)
  act(() => root.render(<ProposalBar />))
}

beforeEach(() => {
  (globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  setLang('ru')
  vi.clearAllMocks()
  vi.mocked(useDecisionShown).mockReturnValue(false)
  currentReview = null
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
})

afterEach(() => {
  act(() => root.unmount())
  host.remove()
  document.getElementById('ls-tab-events')?.remove()
  vi.useRealTimers()
})

describe('ProposalBar', () => {
  it('keeps an empty live region when no review is pending', () => {
    render()
    expect(host.querySelector('.sh-proposal')).toBeNull()
    expect(host.querySelector('[role="status"]')?.textContent).toBe('')
  })

  it.each(events)('shows a compact $type alert with its kind icon', (event) => {
    currentReview = review(event)
    render()
    expect(host.querySelector(`.sh-proposal-${event.type} .sh-proposal-kind path`)).not.toBeNull()
    expect(host.querySelector('.sh-proposal-title')?.textContent).toContain('Нужно решение')
    expect(host.querySelector('.sh-proposal-summary')?.textContent).toContain('1 изменение')
    expect(host.querySelector('[role="status"]')?.textContent).toContain('1 изменение')
  })

  it('opens Day events and keeps details available by keyboard', () => {
    vi.useFakeTimers()
    currentReview = review(events[2])
    const eventsTab = document.createElement('button')
    eventsTab.id = 'ls-tab-events'
    const openEvents = vi.fn()
    eventsTab.addEventListener('click', openEvents)
    document.body.append(eventsTab)
    render()

    const decision = host.querySelector<HTMLButtonElement>('.sh-proposal-open')!
    const details = host.querySelector<HTMLButtonElement>('.sh-proposal-details')!
    act(() => decision.click())
    expect(setDayMode).toHaveBeenCalledWith('simulation')
    expect(setWorkspace).toHaveBeenCalledWith('day')
    act(() => vi.runAllTimers())
    expect(openEvents).toHaveBeenCalledOnce()
    act(() => details.click())
    expect(openReviewDetails).toHaveBeenCalledOnce()

    act(() => decision.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape', bubbles: true })))
    expect(host.querySelector('.sh-proposal-tooltip')?.hasAttribute('hidden')).toBe(true)
  })

  it('hides the duplicate alert while the Day decision is shown', () => {
    currentReview = review(events[2])
    vi.mocked(useDecisionShown).mockReturnValue(true)
    render()
    expect(host.querySelector('.sh-proposal')).toBeNull()
    expect(host.querySelector('[role="status"]')?.textContent).toBe('')
    expect(workspaceStatus('day', { plan: null, review: currentReview, sim: {} as EditorContextValue['sim'], simTouched: false }, (key) => key).text).toBe('ui.shell.status.decision')
  })
})
