// @vitest-environment jsdom
import { act, type ComponentProps } from 'react'
import { createRoot, type Root } from 'react-dom/client'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'

import { DataContext } from '../src/data/hooks'
import { fixtureTransport } from '../src/data/fixture-transport'
import { createDataStore } from '../src/data/store'
import { setServerDictionaries } from '../src/i18n/i18n'
import { KernelExplanations } from '../src/inspector/KernelExplanations'
import { KernelError } from '../src/kernel/client'
import type { CardView } from '../src/kernel/types'

import skills from '../../backend/planner/plugins/skills_equipment/i18n/ru.json'
import duration from '../../backend/planner/plugins/duration_normative/i18n/ru.json'
import emergency from '../../backend/planner/plugins/emergency_dispatch/i18n/ru.json'

const target = { dayId: 'day-1', planId: 'plan-1', orderId: 'order-1' }
const explanation = (key: string, params: CardView['explanations'][number]['message']['params'] = {}): CardView['explanations'][number] => ({
  message: { key, params }, order_id: 'order-1', engineer_id: 'engineer-1', topic: key.split('.')[0],
})
let root: Root
let host: HTMLDivElement

beforeEach(() => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  setServerDictionaries({ ru: { 'skills-equipment': skills, 'duration-normative': duration, 'emergency-dispatch': emergency } })
  host = document.createElement('div')
  document.body.append(host)
  root = createRoot(host)
})

afterEach(() => {
  act(() => root.unmount())
  host.remove()
  setServerDictionaries({})
})

function fake(card: CardView = { explanations: [], recommendations: [] }) {
  const query = vi.fn(async <T,>() => card as T)
  const store = createDataStore(fixtureTransport({ query }))
  return { store, query }
}

async function render(store: ReturnType<typeof createDataStore>, props: ComponentProps<typeof KernelExplanations> = target) {
  await act(async () => {
    root.render(<DataContext.Provider value={store}><KernelExplanations {...props} /></DataContext.Provider>)
  })
}

describe('kernel card explanations', () => {
  it('queries the shown order and renders dispatcher messages in backend order after expanding', async () => {
    const { store, query } = fake({ explanations: [
      explanation('skills-equipment.skill-ok', { skill: 'emergency' }),
      explanation('duration-normative.normative', { name: 'Авария', tech: 60, docs: 20 }),
      explanation('emergency-dispatch.chosen'),
      explanation('skills-equipment.no-equipment', { title: 'Роутер', amount: 2 }),
    ], recommendations: [] })
    await render(store)

    expect(query).toHaveBeenCalledWith('kernel.card', { day_id: 'day-1', plan_id: 'plan-1', order_id: 'order-1', engineer_id: null })
    const details = host.querySelector('details')!
    expect(details.open).toBe(false)
    expect(host.querySelector('summary')?.textContent).toBe('Почему так')
    await act(async () => { host.querySelector('summary')!.click() })
    expect(details.open).toBe(true)
    expect([...host.querySelectorAll('li')].map((line) => line.textContent)).toEqual([
      'Навык «Аварийные работы» есть у инженера',
      'Норматив «Авария»: 60 мин работ + 20 мин документов',
      emergency.chosen,
      'Для заявки нужно взять Роутер ×2, а бригада столько с собой не берёт: нужно увеличить утренний запас',
    ])
  })

  it('scopes engineer explanations to the shown plan and refreshes them after edits', async () => {
    const card: CardView = { explanations: [explanation('emergency-dispatch.chosen')], recommendations: [] }
    const { store, query } = fake(card)
    await render(store, { dayId: 'day-1', planId: 'preview-plan', engineerId: 'engineer-1' })

    expect(query).toHaveBeenCalledWith('kernel.card', { day_id: 'day-1', plan_id: 'preview-plan', order_id: null, engineer_id: 'engineer-1' })
    card.explanations = [explanation('skills-equipment.skill-ok', { skill: 'local' })]
    await act(async () => { store.invalidate() })
    expect(host.querySelector('li')?.textContent).toBe('Навык «Локальные работы» есть у инженера')
    expect(host.textContent).not.toContain(emergency.chosen)
  })

  it('hides an empty card', async () => {
    await render(fake().store)
    expect(host.childElementCount).toBe(0)
  })

  it('shows loading while the requested card is pending', async () => {
    const { store, query } = fake()
    query.mockImplementation(() => new Promise(() => undefined))
    await render(store)
    expect(host.querySelector('[role=status]')?.textContent).toBe('Загружаем объяснения...')
  })

  it('shows a failed read and retries through the existing query store', async () => {
    const { store, query } = fake({ explanations: [explanation('emergency-dispatch.chosen')], recommendations: [] })
    query.mockRejectedValueOnce(new KernelError(422, { reasons: [{ key: 'emergency-dispatch.no-engineer', params: {} }] }))
    await render(store)
    expect(host.querySelector('[role=alert]')?.textContent).toBe('На смене нет инженера с навыком аварий')
    await act(async () => { host.querySelector('summary')!.click(); host.querySelector('button')!.click() })
    expect(query).toHaveBeenCalledTimes(2)
    expect(host.querySelector('[role=alert]')).toBeNull()
    expect(host.querySelector('li')?.textContent).toBe(emergency.chosen)
  })

  it('resets the disclosure and drops old messages when the shown plan or target changes', async () => {
    const { store, query } = fake({ explanations: [explanation('emergency-dispatch.chosen')], recommendations: [] })
    await render(store)
    await act(async () => { host.querySelector('summary')!.click() })
    query.mockImplementation(() => new Promise(() => undefined))
    await render(store, { dayId: 'day-1', planId: 'plan-2', orderId: 'order-2' })

    expect(query).toHaveBeenLastCalledWith('kernel.card', { day_id: 'day-1', plan_id: 'plan-2', order_id: 'order-2', engineer_id: null })
    expect(host.querySelector('details')?.open).toBe(false)
    expect(host.querySelectorAll('li')).toHaveLength(0)
    expect(host.textContent).not.toContain(emergency.chosen)
  })
})
