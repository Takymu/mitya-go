// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'

import type { Simulation } from './sim'
import { useSimulation } from './useSimulation'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

it('publishes the final clock when playback completes automatically', () => {
  let frame: FrameRequestCallback | undefined
  vi.stubGlobal('requestAnimationFrame', (callback: FrameRequestCallback) => { frame = callback; return 1 })
  vi.stubGlobal('cancelAnimationFrame', vi.fn())
  const now = vi.spyOn(performance, 'now').mockReturnValue(0)
  const onClock = vi.fn()
  const root = createRoot(document.createElement('div'))
  let sim: Simulation
  function Consumer() {
    sim = useSimulation({ range: [480, 481], run: async () => undefined, onClock })
    return null
  }
  act(() => root.render(<Consumer />))
  act(() => sim!.toggle())
  act(() => frame!(1000))
  expect(sim!.clock).toBe(481)
  expect(sim!.playing).toBe(false)
  expect(onClock).toHaveBeenCalledTimes(1)
  expect(onClock).toHaveBeenCalledWith(481)
  act(() => root.unmount())
  now.mockRestore()
  vi.unstubAllGlobals()
})
