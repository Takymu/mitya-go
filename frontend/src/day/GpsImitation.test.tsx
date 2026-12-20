// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import { GpsImitation } from './GpsImitation'

const { command, query } = vi.hoisted(() => ({
  command: vi.fn(async () => ({})),
  query: vi.fn(async (name: string): Promise<string[] | boolean> => name.endsWith('.enabled') ? false : []),
}))

vi.mock('../kernel/client', () => ({ command, query }))

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

afterEach(() => {
  document.body.innerHTML = ''
  vi.clearAllMocks()
})

async function mounted() {
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)
  await act(async () => {
    root.render(<GpsImitation dayId="d1" />)
  })
  return { host, root }
}

it('connects the engineers without a link to the GPS simulation and shows how many it drives', async () => {
  query.mockResolvedValueOnce([]).mockResolvedValueOnce(false).mockResolvedValueOnce(['e2', 'e3']).mockResolvedValueOnce(true)
  const { host, root } = await mounted()

  await act(async () => {
    host.querySelector('button')!.click()
  })

  expect(command).toHaveBeenCalledWith({ name: 'field-sim.connect', day_id: 'd1' })
  expect(query).toHaveBeenCalledWith('field-sim.driven', { day_id: 'd1' })
  expect(host.textContent).toContain('2')
  act(() => root.unmount())
})

it('turns the GPS simulation off from the compact state', async () => {
  query.mockResolvedValueOnce(['e2']).mockResolvedValueOnce(true).mockResolvedValueOnce([]).mockResolvedValueOnce(false)
  const { host, root } = await mounted()

  await act(async () => {
    host.querySelector<HTMLButtonElement>('.dy-gps-off')!.click()
  })

  expect(command).toHaveBeenCalledWith({ name: 'field-sim.disconnect', day_id: 'd1' })
  expect(host.querySelector('.dy-gps-off')).toBeNull()
  act(() => root.unmount())
})

it('keeps the off action when imitation is enabled but every engineer has a phone link', async () => {
  query.mockImplementation(async (name: string) => name === 'field-sim.enabled' ? true : [])
  const { host, root } = await mounted()

  expect(host.querySelector('.dy-gps-off')).not.toBeNull()
  await act(async () => host.querySelector<HTMLButtonElement>('.dy-gps-off')!.click())

  expect(command).toHaveBeenCalledWith({ name: 'field-sim.disconnect', day_id: 'd1' })
  act(() => root.unmount())
})
