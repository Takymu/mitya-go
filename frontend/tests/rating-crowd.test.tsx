// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { byScore } from '../src/components/useJobCandidates'
import { DataContext } from '../src/data/hooks'
import { fixture } from '../src/data/fixture-transport'
import { kernelDisplay } from '../src/data/kernel-display'
import type { DataStore } from '../src/data/store'
import { NO_FILTER } from '../src/engineer-filter'
import { setLang } from '../src/i18n/i18n'
import * as kernelClient from '../src/kernel/client'
import type { PluginStatus } from '../src/kernel/types'
import { kernelOf } from '../src/kernel/useKernel'
import { EngineerList } from '../src/lists/EngineerList'
import { EditorContext, type EditorContextValue } from '../src/shell/editor-context'
import { SlotContextProvider } from '../src/slots/Slot'
import { DayMetaDialog } from '../src/tree/DayMetaDialog'
import type { Plan } from '../src/types'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const SCORES: Record<string, number> = { LOW: 3.9, TOP: 4.9, MID: 4.5 }
const noop = () => undefined
const kernel = kernelOf({ state: 'on', plugins: [{ enabled: true, manifest: { id: 'rating' } } as PluginStatus] })
let root: Root
let host: HTMLDivElement

beforeEach(() => {
  setLang('ru')
  HTMLDialogElement.prototype.showModal = function () {
    this.open = true
  }
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
})

afterEach(async () => {
  await act(async () => root.unmount())
  host.remove()
  vi.restoreAllMocks()
})

function crowd(objective: Plan['params']['objective']) {
  const { scenario, plan } = kernelDisplay(fixture('kernel.plan'), null)!
  const base = scenario.engineers[0]
  scenario.engineers = Object.keys(SCORES).map((id) => ({ ...base, id, name: id, reserve: false }))
  plan.params.objective = objective
  plan.routes = []
  const value = { dayId: plan.scenario_id, planId: plan.id, planVersion: 1, selection: { orders: [], engineers: [] }, at: null, workspace: 'planning' as const }
  return <SlotContextProvider value={value} kernel={kernel}><EngineerList scenario={scenario} plan={plan} liveRoutes={null} selected={null} selectedOrder={null} onSelect={noop} onSelectOrder={noop} simStates={null} unavailable={new Set()} group={null} onGoToPlace={noop} filter={NO_FILTER} onFilter={noop} onHover={noop} /></SlotContextProvider>
}

async function names(objective: Plan['params']['objective']) {
  vi.spyOn(kernelClient, 'query').mockImplementation(async <T,>(_name: string, args: Record<string, unknown>) => ({ score: SCORES[args.engineer_id as string], count: 60, tier: 'good', reviews: [] }) as T)
  await act(async () => root.render(crowd(objective)))
  return [...host.querySelectorAll('.eng-name-text')].map((node) => node.textContent)
}

it('lists idle engineers by rating when rating priority is the objective', async () => {
  expect(await names('rating_priority')).toEqual(['TOP', 'MID', 'LOW'])
  expect(host.querySelectorAll('.eng.idle')).toHaveLength(3)
})

it('keeps the day order for other objectives', async () => {
  expect(await names('auto')).toEqual(['LOW', 'TOP', 'MID'])
})

it('puts unrated candidates after rated ones', () => {
  const rows = [{ id: 'none', rating: null }, { id: 'low', rating: { score: 3.8 } }, { id: 'top', rating: { score: 4.8 } }]
  expect(byScore(rows, (row) => row.rating?.score).map((row) => row.id)).toEqual(['top', 'low', 'none'])
})

it('resizes the day crew from the crew dialog', async () => {
  const command = vi.fn().mockResolvedValue({})
  const invalidate = vi.fn()
  const store = { transport: { command }, invalidate } as unknown as DataStore
  const editor = { dayId: 'today', days: [], busy: false, setDay: vi.fn() } as unknown as EditorContextValue
  const project = { id: 'today', title: 'Сегодня', date: '2026-10-20', zone: null, zoneTitle: null, plans: [] }
  const onClose = vi.fn()
  act(() => root.render(<DataContext.Provider value={store}><EditorContext.Provider value={editor}><DayMetaDialog project={project} initialFocus="crew" returnFocus={null} onClose={onClose} /></EditorContext.Provider></DataContext.Provider>))
  const dialog = document.querySelector<HTMLDialogElement>('.tr-day-meta-dialog')!
  expect(dialog.querySelector('h2')?.textContent).toBe('Состав бригад')
  const input = dialog.querySelector<HTMLInputElement>('input[name="crewCount"]')!
  expect(input.value).toBe('120')
  expect(document.activeElement).toBe(input)
  await act(async () => dialog.querySelector('form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })))
  expect(command).toHaveBeenCalledWith({ name: 'data-beeline.resize-crew', day_id: 'today', args: { count: 120 } })
  expect(invalidate).toHaveBeenCalledOnce()
  expect(onClose).toHaveBeenCalled()
})
