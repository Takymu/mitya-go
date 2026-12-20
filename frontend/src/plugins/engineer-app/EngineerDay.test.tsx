// @vitest-environment jsdom
import { act, createRef } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import type { Step } from './engineer-day'
import { StepBar } from './EngineerDay'
import { createMarkStore, statusEvent } from './field'

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

const STEPS: Step[] = [
  { stage: 'departed', state: 'done', minute: 540 },
  { stage: 'arrived', state: 'next', minute: 600 },
  { stage: 'finished', state: 'later', minute: 660 },
]

function button(host: HTMLElement, text: string): HTMLButtonElement {
  return [...host.querySelectorAll<HTMLButtonElement>('button')].find((item) => item.textContent === text)!
}

afterEach(() => {
  document.body.innerHTML = ''
})

it('sends the interrupted status from the customer-away button after a confirmation', async () => {
  const send = vi.fn(async () => undefined)
  const store = createMarkStore(`away-test-${Math.random()}`, send)
  const host = document.createElement('div')
  document.body.append(host)
  const root = createRoot(host)

  act(() => {
    root.render(
      <StepBar
        steps={STEPS}
        ready
        navigatorButton={createRef<HTMLButtonElement>()}
        onPress={() => undefined}
        away={store.away()['o1']}
        onInterrupt={() => void store.interrupt('o1', 36_000)}
      />,
    )
  })

  act(() => button(host, 'Клиента нет дома').click())
  expect(host.textContent).toContain('Прервать визит?')
  expect(send).not.toHaveBeenCalled()

  await act(async () => {
    button(host, 'Прервать визит').click()
  })

  expect(send).toHaveBeenCalledTimes(1)
  expect(send.mock.calls[0].slice(0, 3)).toEqual(['o1', 'interrupted', 36_000])
  expect(statusEvent('e1', 'o1', 'interrupted', 36_000)).toEqual({
    type: 'status',
    engineer_id: 'e1',
    order_id: 'o1',
    status: 'interrupted',
    at_s: 36_000,
  })
  act(() => root.unmount())
})
