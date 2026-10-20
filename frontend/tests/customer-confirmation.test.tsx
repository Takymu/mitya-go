// @vitest-environment jsdom
import { act } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { useUndoCommand } from '../src/commands/undo'
import { DataContext, useKernelPlan } from '../src/data/hooks'
import { fixture, fixtureTransport } from '../src/data/fixture-transport'
import { createDataStore } from '../src/data/store'
import { useEdit } from '../src/data/useEdit'
import { setServerDictionaries } from '../src/i18n/i18n'
import { CustomerConfirmation } from '../src/inspector/CustomerConfirmation'
import { KernelError, type CommandInput } from '../src/kernel/client'
import type { CardView } from '../src/kernel/types'
import { NO_DAY_TAGS } from '../src/lists/use-day-tags'

import ru from '../../backend/planner/plugins/customer_confirmation/i18n/ru.json'

const DAY = 'day-kernel-0102'
const PLAN = 'p-0102'
let root: Root | null = null
let host: HTMLElement | null = null

function fake(initial: number | null = null) {
  const plan = fixture('kernel.plan')
  plan.day.id = DAY
  plan.plan!.id = PLAN
  plan.plan!.version = 2
  let confirmed = initial
  let previous: number | null = null
  const commands: CommandInput[] = []
  const state = { refusal: false }
  const store = createDataStore(fixtureTransport({
    query: async <T,>(name: string) => {
      if (name === 'kernel.plan') return structuredClone(plan) as T
      if (name === 'kernel.card') {
        const card: CardView = { explanations: confirmed === null ? [] : [{
          message: { key: 'customer-confirmation.confirmed', params: { at: confirmed, start: confirmed - 30, end: confirmed + 30 } },
          order_id: 'V-002', engineer_id: null, topic: 'customer-confirmation',
        }], recommendations: [] }
        return card as T
      }
      throw new Error(`unexpected query ${name}`)
    },
    command: async (call) => {
      commands.push(call)
      if (state.refusal) throw new KernelError(422, { reasons: [{ key: 'customer-confirmation.outside-window', params: { order: 'V-002', start: 540, end: 1080 } }] })
      if (call.expected_version !== plan.plan!.version) throw new KernelError(409)
      if (call.name === 'kernel.undo') {
        confirmed = previous
        plan.undo = null
      } else {
        previous = confirmed
        confirmed = call.name === 'customer-confirmation.cancel' ? null : Number(call.args?.at_min)
        plan.undo = { seq: commands.length, action: call.name, reverts: null, at: '', actor: { kind: 'session', id: 'test', subject: null } }
      }
      plan.plan!.version += 1
      return { seq: commands.length, day_id: DAY, plan_id: PLAN, version: plan.plan!.version, result: {} }
    },
  }))
  return { store, commands, state }
}

function Confirmation() {
  const plan = useKernelPlan(DAY, PLAN)
  const edit = useEdit({ day_id: DAY, plan_id: PLAN })
  useUndoCommand({ tags: NO_DAY_TAGS, routeUndo: async () => undefined, routeEnabled: false, busy: edit.state === 'sending', kernelOwned: true, kernelReady: plan.state === 'ready', kernelAvailable: plan.data?.undo != null, kernelUndo: () => edit.run({ name: 'kernel.undo' }) })
  return <CustomerConfirmation dayId={DAY} planId={PLAN} orderId="V-002" busy={false} at={840} />
}

async function mount(store: ReturnType<typeof createDataStore>) {
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
  await act(async () => { root!.render(<DataContext.Provider value={store}><Confirmation /></DataContext.Provider>) })
  await flush()
  return host
}

async function flush() {
  for (let index = 0; index < 3; index += 1) {
    await act(async () => { await new Promise((resolve) => setTimeout(resolve, 0)) })
  }
}

async function choose(box: HTMLElement, value: string) {
  const input = box.querySelector<HTMLInputElement>('input')!
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, value)
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
}

async function confirm(box: HTMLElement) {
  await act(async () => { box.querySelector('form')!.dispatchEvent(new Event('submit', { bubbles: true, cancelable: true })) })
  await flush()
}

beforeEach(() => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  setServerDictionaries({ ru: { 'customer-confirmation': ru } })
})

afterEach(() => {
  act(() => root?.unmount())
  host?.remove()
  root = null
  host = null
  vi.restoreAllMocks()
})

describe('customer confirmation', () => {
  it('confirms integer minutes and shows the server confirmed window', async () => {
    const { store, commands } = fake()
    const box = await mount(store)
    expect(box.querySelector('label')?.textContent).toBe('Клиент подтвердил время')
    await choose(box, '15:45')
    await confirm(box)

    expect(commands).toHaveLength(1)
    expect(commands[0]).toMatchObject({ name: 'customer-confirmation.confirm', day_id: DAY, plan_id: PLAN, expected_version: 2, at: 840, args: { order_id: 'V-002', at_min: 945 } })
    expect(box.querySelector('[role=status]')?.textContent).toContain('15:15-16:15')
    expect([...box.querySelectorAll('button')].map((button) => button.textContent)).toContain('Снять')
  })

  it('cancels a confirmation and refreshes the displayed window', async () => {
    const { store, commands } = fake(945)
    const box = await mount(store)
    await act(async () => { [...box.querySelectorAll('button')].find((button) => button.textContent === 'Снять')!.click() })
    await flush()

    expect(commands[0]).toMatchObject({ name: 'customer-confirmation.cancel', args: { order_id: 'V-002' } })
    expect(box.querySelector('[role=status]')).toBeNull()
  })

  it('shows backend refusal inline and keeps the confirmed window', async () => {
    const { store, state } = fake(945)
    state.refusal = true
    const box = await mount(store)
    await choose(box, '20:00')
    await confirm(box)

    expect(box.querySelector('[role=alert]')?.textContent).toContain('Подтверждённое время должно быть в окне клиента')
    expect(box.querySelector('[role=status]')?.textContent).toContain('15:15-16:15')
    expect(box.querySelector('input')?.getAttribute('aria-describedby')).toBe(box.querySelector('[role=alert]')?.id)
  })

  it('undoes confirmation through the existing single command keyboard listener', async () => {
    const listener = vi.spyOn(window, 'addEventListener')
    const { store, commands } = fake()
    const box = await mount(store)
    await choose(box, '15:45')
    await confirm(box)
    await act(async () => { window.dispatchEvent(new KeyboardEvent('keydown', { code: 'KeyZ', ctrlKey: true, bubbles: true, cancelable: true })) })
    await flush()

    expect(commands.map((call) => call.name)).toEqual(['customer-confirmation.confirm', 'kernel.undo'])
    expect(box.querySelector('[role=status]')).toBeNull()
    expect(new Set(listener.mock.calls.filter(([name]) => name === 'keydown').map(([, callback]) => callback)).size).toBe(1)
  })
})
