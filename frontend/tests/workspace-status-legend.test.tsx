// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'

import type { CursorStates } from '../src/map/useCursorStates'
import { useCursorStates } from '../src/map/useCursorStates'
import type { EngineerState } from '../src/sim'
import { EditorContext, type EditorContextValue } from '../src/shell/editor-context'
import { DayWorkspace } from '../src/workspaces/DayWorkspace'
import { PlanningWorkspace } from '../src/workspaces/PlanningWorkspace'

vi.mock('../src/tools/ToolBar', () => ({ ToolBar: () => <div data-testid="toolbar" /> }))
vi.mock('../src/day/day-mode', () => ({ useDayMode: () => 'simulation' }))
vi.mock('../src/day/use-real-day', () => ({ useRealDay: () => ({ state: 'off', day: null, field: null }) }))
vi.mock('../src/map/useCursorStates', async (load) => ({
  ...(await load<typeof import('../src/map/useCursorStates')>()),
  useCursorStates: vi.fn(),
}))

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

let host: HTMLElement
let root: Root

function engineer(status: EngineerState['status'], id: string): EngineerState {
  return { engineerId: id, status, position: null, orderId: null, until: null, done: 0, total: 0 }
}

const cursor: CursorStates = {
  engineers: { e1: engineer('moving', 'e1'), e2: engineer('onsite', 'e2') },
  pendingOrders: new Set(),
}

async function draw(workspace: 'planning' | 'day', options: { at?: number | null; simMode?: boolean } = {}) {
  const pick = vi.fn()
  const value = {
    at: options.at ?? null,
    cursor,
    sim: { clock: 660 },
    kernelDay: null,
    kernel: {},
    view: {
      simMode: options.simMode ?? false,
      simView: { states: [engineer('moving', 'e1')], statusFilter: null, setStatusFilter: pick },
    },
  } as unknown as EditorContextValue
  const Overlay = workspace === 'planning' ? PlanningWorkspace.MapOverlay! : DayWorkspace.MapOverlay!
  await act(async () => root.render(<EditorContext.Provider value={value}><Overlay /></EditorContext.Provider>))
  return pick
}

beforeEach(() => {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  vi.mocked(useCursorStates).mockReturnValue(cursor)
})

afterEach(() => {
  act(() => root.unmount())
  host.remove()
  vi.clearAllMocks()
})

it('places all eight Planning counts in the map overlay', async () => {
  await draw('planning', { at: 660 })

  const statuses = host.querySelectorAll('.status-legend .status')
  expect(statuses).toHaveLength(8)
  expect(host.querySelector('.status-legend')?.textContent).toContain('в пути 1')
  expect(host.querySelector('.status-legend')?.textContent).toContain('ждут окна 0')
  expect(host.querySelector('.status-legend')?.textContent).toContain('задержка 0')
  expect(host.querySelector('.status-legend')?.textContent).toContain('недоступны 0')
  expect(host.querySelector('.status-legend .is-zero')).not.toBeNull()

  await draw('planning', { at: null })
  expect(host.querySelector('.status-legend')).toBeNull()
})

it('shows Day counts from the current timeline in normal map mode', async () => {
  await draw('day')

  expect(useCursorStates).toHaveBeenCalledWith(660)
  expect(host.querySelectorAll('.status-legend .status')).toHaveLength(8)
  expect(host.querySelector('.status-legend')?.textContent).toContain('на объекте 1')
})

it('keeps Day simulation status filtering in simulation map mode', async () => {
  const pick = await draw('day', { simMode: true })

  expect(host.querySelectorAll('.status-legend .status')).toHaveLength(1)
  await act(async () => host.querySelector<HTMLButtonElement>('.status-legend button')!.click())
  expect(pick).toHaveBeenCalledWith('moving')
})
