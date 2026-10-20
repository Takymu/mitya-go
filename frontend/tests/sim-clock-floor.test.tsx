// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it } from 'vitest'

import { useSimulation } from '../src/useSimulation'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true

const RANGE: [number, number] = [480, 1320]
const MIN = 720
let set: ((minute: number) => void) | null = null
const clocked: number[] = []

function Probe() {
  const sim = useSimulation({ range: RANGE, run: async () => ({}), minClock: MIN, onClock: (minute) => clocked.push(minute) })
  set = sim.setClock
  return <span>{sim.clockLabel}</span>
}

let root: Root
let host: HTMLElement

beforeEach(async () => {
  clocked.length = 0
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => {
    root.render(<Probe />)
  })
  await act(async () => {
    await new Promise((resolve) => setTimeout(resolve, 0))
  })
})

afterEach(() => {
  act(() => root.unmount())
  host.remove()
})

describe('kernel clock floor', () => {
  it('starts at the kernel clock and ignores a backward jump', async () => {
    expect(host.textContent).toBe('12:00')

    await act(async () => {
      set?.(600)
    })
    expect(host.textContent).toBe('12:00')

    await act(async () => {
      set?.(800)
    })
    expect(host.textContent).toBe('13:20')
    expect(clocked).toEqual([720, 800])
  })
})
