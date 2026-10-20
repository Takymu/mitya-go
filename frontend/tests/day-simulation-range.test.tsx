// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { SimulationBar } from '../src/components/Simulation'
import { fixture } from '../src/data/fixture-transport'
import { kernelDisplay } from '../src/data/kernel-display'
import { setLang } from '../src/i18n/i18n'
import { TimeCursor } from '../src/map/TimeCursor'
import { EditorContext, type EditorContextValue } from '../src/shell/editor-context'
import type { Matched, Plan, Scenario } from '../src/types'
import { useDaySimulation } from '../src/useDaySimulation'

vi.mock('../src/commands/registry', () => ({ useCommand: () => undefined }))

type Input = Parameters<typeof useDaySimulation>[0]
let input: Input
let result: ReturnType<typeof useDaySimulation>
let root: Root
let host: HTMLDivElement

const legacyScenario = {
  id: 'legacy',
  engineers: [{ id: 'E01', shift_start: '08:00', shift_end: '18:00' }],
  events: [],
} as unknown as Scenario
const legacyPlan = {
  id: 'legacy-plan',
  routes: [{ stops: [{ arrival: '10:08', travel_min: 25, finish: '16:00' }], end_time: '18:11' }],
} as unknown as Plan

function shownKernel() {
  const view = fixture('kernel.plan')
  view.day.id = 'kernel-day'
  view.engineers = view.engineers.map((engineer) => ({ ...engineer, fields: { ...engineer.fields, shift_start: '08:00', shift_end: '18:00' } }))
  Object.values(view.routes).filter((route) => route.visits.length > 0).forEach((route, index) => {
    route.visits[0].depart = 583 + index * 20
    route.end = index === 0 ? 1331 : 1080
  })
  return kernelDisplay(view, null)!
}

function Probe() {
  result = useDaySimulation(input)
  const editor = { at: null, setAt: vi.fn(), now: null, scenario: input.scenario, plan: input.plan } as unknown as EditorContextValue
  return (
    <EditorContext.Provider value={editor}>
      <SimulationBar sim={result.sim} onReset={() => undefined} />
      <TimeCursor />
    </EditorContext.Provider>
  )
}

async function render() {
  await act(async () => root.render(<Probe />))
}

beforeEach(() => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  setLang('ru')
  localStorage.clear()
  vi.stubGlobal('requestAnimationFrame', vi.fn(() => 1))
  vi.stubGlobal('cancelAnimationFrame', vi.fn())
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  input = {
    state: {
      initial: { scenario: legacyScenario, optimized: legacyPlan } as Matched,
      history: [],
      operationalClock: { current: null },
      pauseSimulation: { current: () => undefined },
    } as unknown as Input['state'],
    scenario: legacyScenario,
    plan: legacyPlan,
    kernelDay: false,
    applyEvent: vi.fn(async () => undefined) as unknown as Input['applyEvent'],
    eventReview: { reviewRef: { current: null } } as unknown as Input['eventReview'],
    run: vi.fn(async () => undefined),
    job: null,
  }
})

afterEach(async () => {
  await act(async () => root.unmount())
  host.remove()
  vi.unstubAllGlobals()
})

describe('displayed day simulation range', () => {
  it('starts legacy playback at the first shift while retaining the map departure range', async () => {
    await render()
    expect(result.sim.range).toEqual([480, 1110])
    expect(result.sim.clockLabel).toBe('08:00')
    expect(result.simTouched).toBe(false)
    expect(input.state.operationalClock.current).toBeNull()
    const sliders = [...host.querySelectorAll<HTMLInputElement>('input[type="range"]')]
    expect(sliders.map((slider) => [slider.min, slider.max, slider.value])).toEqual([['480', '1110', '480'], ['570', '1110', '570']])
    expect([...host.querySelectorAll('.scrub-hours span')].map((label) => label.textContent)).toEqual(['08:00', '10:00', '12:00', '14:00', '16:00', '18:30'])
    expect([...host.querySelectorAll('.tc-hour')].map((label) => label.textContent)).toEqual(['09:30', '12:00', '14:00', '16:00', '18:30'])
    await act(async () => result.sim.toggle())
    expect(result.sim.playing).toBe(true)
    expect(result.sim.clock).toBe(480)
  })

  it('uses the displayed kernel day rather than a retained legacy initial plan', async () => {
    const shown = shownKernel()
    input = { ...input, scenario: shown.scenario, plan: shown.plan, kernelDay: true, minClock: 0 }
    await render()
    expect(result.sim.range).toEqual([480, 1350])
    expect(result.sim.clockLabel).toBe('08:00')
    expect(result.simTouched).toBe(false)
    expect([...host.querySelectorAll('.scrub-hours span')].at(-1)?.textContent).toBe('22:30')
    expect([...host.querySelectorAll('.tc-hour')].at(-1)?.textContent).toBe('22:30')
  })

  it.each(['12:35', '08:01'])('preserves legacy execution time %s when reopening an already started day', async (execution_time) => {
    input.state.initial = { ...input.state.initial!, execution_time }
    await render()
    expect(result.sim.clockLabel).toBe(execution_time)
    expect(input.state.operationalClock.current).toBe(execution_time)
  })

  it('preserves an existing kernel clock before the first departure', async () => {
    const shown = shownKernel()
    input = { ...input, scenario: shown.scenario, plan: shown.plan, kernelDay: true, minClock: 481 }
    await render()
    expect(result.sim.range).toEqual([480, 1350])
    expect(result.sim.clockLabel).toBe('08:01')
    expect(result.simTouched).toBe(true)
    expect(input.state.operationalClock.current).toBe('08:01')
    await act(async () => result.sim.toggle())
    input = { ...input, minClock: 482 }
    await render()
    expect(result.sim.clock).toBe(482)
    expect(result.sim.playing).toBe(true)
    await act(async () => result.sim.setClock(470))
    expect(result.sim.clock).toBe(482)
  })

  it('preserves the kernel clock on entry and during async clock and display updates', async () => {
    const shown = shownKernel()
    const onClock = vi.fn()
    input = { ...input, scenario: shown.scenario, plan: shown.plan, kernelDay: true, minClock: 750, onClock }
    await render()
    expect(result.sim.clock).toBe(750)
    await act(async () => result.sim.toggle())
    const refreshed = shownKernel()
    input = { ...input, scenario: refreshed.scenario, plan: refreshed.plan, minClock: 780 }
    await render()
    expect(result.sim.clock).toBe(780)
    expect(result.sim.playing).toBe(true)
    await act(async () => result.sim.setClock(600))
    expect(result.sim.clock).toBe(780)
    expect(onClock).toHaveBeenLastCalledWith(780)
  })

  it('keeps an unstarted day at the first shift when its plan arrives', async () => {
    const shown = shownKernel()
    input = { ...input, scenario: shown.scenario, plan: null, kernelDay: true, minClock: 0 }
    await render()
    expect(result.sim.clock).toBe(480)
    input = { ...input, plan: shown.plan }
    await render()
    expect(result.sim.clock).toBe(480)
    expect(result.simTouched).toBe(false)
  })

  it('retains playback when a changed route extends the range', async () => {
    const shown = shownKernel()
    input = { ...input, scenario: shown.scenario, plan: shown.plan, kernelDay: true, minClock: 750 }
    await render()
    await act(async () => result.sim.toggle())
    input = { ...input, plan: { ...shown.plan, routes: shown.plan.routes.map((route, index) => index === 0 ? { ...route, end_time: '23:11' } : route) } }
    await render()
    expect(result.sim.range).toEqual([480, 1410])
    expect(result.sim.clock).toBe(750)
    expect(result.sim.playing).toBe(true)
  })
})
