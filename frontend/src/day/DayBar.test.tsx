// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import { DataContext } from '../data/hooks'
import { createDataStore } from '../data/store'
import { DayBar } from './DayBar'
import { restartDay } from './kernel-commands'

const { editor, setDayMode, command } = vi.hoisted(() => ({
  editor: {
    sim: { playing: false, resumeIn: null, clock: 600, range: [480, 1320], busy: false, reset: vi.fn(), toggle: vi.fn(), pause: vi.fn(), setClock: vi.fn() },
    review: null, actions: { planDay: vi.fn() }, kernelDay: true, kernelDayId: 'old',
    setDay: vi.fn(), setWorkspace: vi.fn(), dialogs: {}, scenario: null, panels: {},
    kernel: { plugins: [] },
  },
  setDayMode: vi.fn(),
  command: vi.fn(async () => ({ day_id: 'new' })),
}))

vi.mock('../shell/editor-context', () => ({ useEditor: () => editor }))
vi.mock('../components/Simulation', () => ({ SimulationBar: ({ onReset }: { onReset: () => void }) => <button onClick={onReset}>restart</button> }))
vi.mock('../i18n/I18nProvider', () => ({ useT: () => (key: string) => key }))
vi.mock('../data/hooks', async (original) => ({ ...await original<typeof import('../data/hooks')>(), useDayView: () => ({ state: 'ready', data: { plan: {}, clock_s: 0 } }) }))
vi.mock('./use-real-day', () => ({ useRealDay: () => ({ state: 'ready', day: { clock_s: 0 } }) }))
vi.mock('./emergency-tool', () => ({ useEmergencyTool: vi.fn() }))
vi.mock('./day-mode', () => ({ useDayMode: () => 'simulation', missingFieldRequirement: () => null, setDayMode }))

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

afterEach(() => vi.clearAllMocks())

async function mounted() {
  const host = document.createElement('div')
  const root = createRoot(host)
  const store = createDataStore({ command } as unknown as Parameters<typeof createDataStore>[0])
  await act(async () => root.render(<DataContext.Provider value={store}><DayBar /></DataContext.Provider>))
  return { host, root }
}

it('starts an advancing kernel clock before entering execution', async () => {
  const { host, root } = await mounted()
  await act(async () => host.querySelectorAll<HTMLButtonElement>('[role="radio"]')[1].click())
  expect(command).toHaveBeenCalledWith({ name: 'kernel.clock', day_id: 'old', args: { at_s: 36000, running: true } })
  expect(setDayMode).toHaveBeenCalledWith('execution')
  act(() => root.unmount())
})

it('restarts the kernel day and clears the local simulation journal', async () => {
  const { host, root } = await mounted()
  await act(async () => host.querySelector<HTMLButtonElement>('.sim-bar > button')!.click())
  expect(command).toHaveBeenCalledWith({ name: 'kernel.restart', day_id: 'old' })
  expect(editor.setDay).toHaveBeenCalledWith('new')
  expect(editor.sim.reset).toHaveBeenCalledWith([], 480, [])
  expect(editor.actions.planDay).not.toHaveBeenCalled()
  act(() => root.unmount())
})

it('seeds a restarted historical day before exposing it to simulation bounds', async () => {
  const transport = { command } as unknown as Parameters<typeof restartDay>[0]
  await restartDay(transport, 'old')
  expect(command).toHaveBeenNthCalledWith(2, { name: 'kernel.clock', day_id: 'new', args: { at_s: 0 } })
})
