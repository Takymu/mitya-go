// @vitest-environment jsdom
import { act, useMemo, useState } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import type { Simulation } from '../src/sim'
import { EditorContext, type EditorContextValue } from '../src/shell/editor-context'
import { EMERGENCY_TOOL, setEmergencyTool, useEmergencyTool } from '../src/day/emergency-tool'
import { SELECT_TOOL, setActiveTool, toggleActiveTool, useActiveTool } from '../src/tools/registry'
import type { EventKind } from '../src/types'

let root: Root | null = null
let host: HTMLElement | null = null
let state: {
  form: EventKind | null
  picked: [number, number] | null
  sim: Pick<Simulation, 'busy' | 'add'>
} | null = null

beforeEach(() => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
})

function Harness({ initialForm = null }: { initialForm?: EventKind | null }) {
  const [form, setForm] = useState<EventKind | null>(initialForm)
  const [picked, setPicked] = useState<[number, number] | null>(null)
  const sim = useMemo(() => ({ busy: false, add: vi.fn() }), [])
  state = { form, picked, sim }
  const editor = {
    sim,
    view: {
      simView: { form, setForm, picked, setPicked },
      workspaceScenario: {},
    },
  } as unknown as EditorContextValue

  return (
    <EditorContext.Provider value={editor}>
      <ToolContent form={form} picked={picked} />
    </EditorContext.Provider>
  )
}

function ToolContent({ form, picked }: { form: EventKind | null; picked: [number, number] | null }) {
  const active = useEmergencyTool(true)
  const tool = useActiveTool()

  return (
    <>
      <output data-active={active} data-form={form ?? ''} data-picked={picked?.join(',') ?? ''} />
      <button type="button" onClick={() => tool?.onMapClick?.({ lat: 55.7, lon: 37.6 }, { dayId: null, planId: null, planVersion: null, selection: { orders: [], engineers: [] }, at: null, workspace: 'day' })}>
        Pick point
      </button>
    </>
  )
}

async function mount(initialForm?: EventKind | null) {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => root!.render(<Harness initialForm={initialForm} />))
  return host
}

afterEach(() => {
  act(() => root?.unmount())
  setActiveTool(SELECT_TOOL)
  host?.remove()
  root = null
  host = null
  state = null
  vi.restoreAllMocks()
})

describe('emergency map tool', () => {
  it('opens the emergency form with the picked point and waits for confirmation', async () => {
    const box = await mount()
    await act(async () => setEmergencyTool(true))
    await act(async () => box.querySelector('button')!.click())

    expect(box.querySelector('output')?.dataset.form).toBe('urgent_order')
    expect(box.querySelector('output')?.dataset.picked).toBe('55.7,37.6')
    expect(box.querySelector('output')?.dataset.active).toBe('false')
    expect(state?.sim.add).not.toHaveBeenCalled()
  })

  it('closes a pending emergency form with Escape after the tool returns to Select', async () => {
    const box = await mount()
    await act(async () => setEmergencyTool(true))
    await act(async () => box.querySelector('button')!.click())
    await act(async () => window.dispatchEvent(new KeyboardEvent('keydown', { code: 'Escape', key: 'Escape', bubbles: true, cancelable: true })))

    expect(box.querySelector('output')?.dataset.active).toBe('false')
    expect(box.querySelector('output')?.dataset.form).toBe('')
    expect(box.querySelector('output')?.dataset.picked).toBe('')
    expect(state?.sim.add).not.toHaveBeenCalled()
  })

  it('cancels the armed tool with Escape and leaves another form open', async () => {
    const box = await mount('new_order')
    await act(async () => setEmergencyTool(true))
    await act(async () => window.dispatchEvent(new KeyboardEvent('keydown', { code: 'Escape', key: 'Escape', bubbles: true, cancelable: true })))

    expect(box.querySelector('output')?.dataset.active).toBe('false')
    expect(box.querySelector('output')?.dataset.form).toBe('new_order')
    expect(state?.picked).toBeNull()
  })

  it('can be reactivated, then cancels its pending form on repeated toolbar activation', async () => {
    const box = await mount()
    await act(async () => setEmergencyTool(true))
    await act(async () => box.querySelector('button')!.click())
    await act(async () => toggleActiveTool(EMERGENCY_TOOL))
    expect(box.querySelector('output')?.dataset.active).toBe('true')

    await act(async () => toggleActiveTool(EMERGENCY_TOOL))

    expect(box.querySelector('output')?.dataset.active).toBe('false')
    expect(box.querySelector('output')?.dataset.form).toBe('')
    expect(box.querySelector('output')?.dataset.picked).toBe('')
    expect(state?.sim.add).not.toHaveBeenCalled()
  })
})
