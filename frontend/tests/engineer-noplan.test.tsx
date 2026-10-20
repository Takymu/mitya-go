// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import { fixture } from '../src/data/fixture-transport'
import { kernelDisplay } from '../src/data/kernel-display'
import { setLang } from '../src/i18n/i18n'
import { Inspector } from '../src/inspector/Inspector'
import * as client from '../src/kernel/client'
import type { PluginStatus } from '../src/kernel/types'
import { kernelOf } from '../src/kernel/useKernel'
import { SKILL_RU, TRANSPORT_RU } from '../src/labels'
import { NO_DAY_TAGS } from '../src/lists/use-day-tags'
import engineerLink from '../src/plugins/engineer-link'
import { EditorContext, type EditorContextValue } from '../src/shell/editor-context'
import { SlotContextProvider } from '../src/slots/Slot'

const display = kernelDisplay(fixture('kernel.plan'), null)!
const engineer = display.scenario.engineers.find((item) => display.plan.routes.some((route) => route.engineer_id === item.id && route.stops.length > 0))!
const rating = { score: 4.75, count: 1, tier: 'excellent', reviews: [{ stars: 5, comment: 'Приехал вовремя', order_id: 'O01' }] }
let root: Root
let host: HTMLDivElement

beforeEach(() => {
  vi.stubGlobal('IS_REACT_ACT_ENVIRONMENT', true)
  Element.prototype.scrollIntoView = vi.fn()
  setLang('ru')
  vi.spyOn(client, 'query').mockImplementation(async (name) => name === 'rating.engineer' ? rating : [])
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
})

afterEach(() => {
  act(() => root.unmount())
  host.remove()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
})

async function draw(withPlan = false, withRating = true, dayId: string | null = display.scenario.id) {
  const plan = withPlan ? display.plan : null
  const kernel = kernelOf({ state: 'on', plugins: ['rating', 'engineer-link'].map((id) => ({
    enabled: id !== 'rating' || withRating,
    manifest: { id, frontend: true },
  } as PluginStatus)) })
  const selection = { orders: [], engineers: [engineer.id] }
  const editor = {
    workspace: 'planning',
    dayId: display.scenario.id,
    kernelDayId: null,
    kernel,
    view: { workspaceScenario: display.scenario, workspacePlan: plan, simMode: false },
    plan,
    selection,
    selectOrder: vi.fn(),
    selectEngineer: vi.fn(),
    map: { selectedOrder: null, selectOrder: vi.fn() },
    changes: { unavailable: new Set() },
    cursor: { engineers: { [engineer.id]: { status: 'working', done: 2, total: 3 } } },
    now: null,
    actions: { changeSettings: vi.fn() },
    tags: { ...NO_DAY_TAGS, enabled: true, index: { order: {}, engineer: { [engineer.id]: ['Старший инженер'] } } },
  } as unknown as EditorContextValue
  const value = { dayId, planId: plan?.id ?? null, planVersion: null, selection, at: null, workspace: 'planning' as const }
  await act(async () => {
    root.render(<EditorContext.Provider value={editor}>
      <SlotContextProvider value={value} kernel={kernel} plugins={[engineerLink]}>
        <Inspector />
      </SlotContextProvider>
    </EditorContext.Provider>)
  })
}

it('opens the complete engineer inspector without a plan and loads day reviews', async () => {
  await draw()

  expect(host.querySelector('[role="tab"][aria-selected="true"]')?.textContent).toContain(engineer.name)
  const panel = host.querySelector(`[aria-label="${engineer.name}"]`)!
  expect(panel).not.toBeNull()
  expect(panel.textContent).toContain(`${engineer.shift_start}-${engineer.shift_end}`)
  expect(panel.textContent).toContain(TRANSPORT_RU[engineer.transport])
  for (const skill of engineer.skills) {
    expect(panel.textContent).toContain(SKILL_RU[skill].toLowerCase())
  }
  expect(panel.textContent).toContain(engineer.start.address)
  expect(panel.querySelector('select')).toBeNull()
  expect(panel.querySelector('.stage2-details .field')?.textContent).toContain('Начало смены')
  expect(panel.querySelector('.stage2-details .field')?.textContent).toMatch(/Исходная точка|Офис|Дом/)
  expect(panel.textContent).toContain('Оценка 4.75 · 1 отзыв · отличный')
  act(() => panel.querySelector<HTMLElement>('.engineer-reviews summary')!.click())
  expect(panel.querySelector('details')?.open).toBe(true)
  expect(panel.querySelector('blockquote')?.textContent).toBe('Приехал вовремя')
  expect(panel.textContent).toContain('Старший инженер')
  expect(panel.querySelector('.tag-editor-form')).not.toBeNull()
  expect(panel.querySelector('.el-section')).not.toBeNull()
  expect(panel.querySelector('.el-section button')?.textContent).toContain('Выдать ссылку')
  expect(panel.querySelector('.in-load, .mini, .eng-detail, .status')).toBeNull()
  expect(client.query).toHaveBeenCalledWith('rating.engineer', { day_id: display.scenario.id, engineer_id: engineer.id })
  expect(client.query).not.toHaveBeenCalledWith('rating.engineer', expect.objectContaining({ plan_id: expect.anything() }))
})

it('shows load and visits only while a plan is open', async () => {
  await draw(true)
  expect(host.querySelector('.in-load .mini')).not.toBeNull()
  expect(host.querySelector('.eng-detail')).not.toBeNull()

  await draw()
  expect(host.querySelector('.in-load, .mini, .eng-detail, .status')).toBeNull()
  expect(host.textContent).toContain(engineer.start.address)
  expect(host.textContent).toContain('Приехал вовремя')
})

it('keeps roster rating and start data when the rating plugin is unavailable', async () => {
  await draw(false, false)

  expect(host.querySelector('.engineer-reviews')).not.toBeNull()
  expect(host.querySelector('.engineer-reviews [role="status"]')).toBeNull()
  expect(host.textContent).toContain(engineer.start.address)
  expect(client.query).not.toHaveBeenCalledWith('rating.engineer', expect.anything())
})

it('does not leave legacy day reviews loading without a kernel day', async () => {
  await draw(false, true, null)

  expect(host.querySelector('.engineer-reviews [role="status"]')).toBeNull()
  expect(client.query).not.toHaveBeenCalledWith('rating.engineer', expect.anything())
})
