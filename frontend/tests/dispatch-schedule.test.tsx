// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { afterEach, expect, it, vi } from 'vitest'

import { Schedule } from '../src/dispatch/Schedule'
import type { DailySchedule, Shift, VisitSlot } from '../src/dispatch/data'

;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
vi.mock('../src/dispatch/Map', () => ({ CityMap: () => null }))

const first: VisitSlot = {
  job: '1046',
  depart: 620,
  start: 630,
  finish: 670,
  minutes: 10,
  metres: 1400,
  late: false,
}
const next = { ...first, job: '1047', depart: 645, start: 660, finish: 695, minutes: 15 }
const row = (slots: VisitSlot[]) => ({
  slots,
  free: [],
  closed: [],
  work: 0,
  travel: slots.reduce((s, v) => s + v.minutes, 0),
})
const baseline: DailySchedule = { m1: row([first]), m3: row([]), m6: row([next]) }
const preview: DailySchedule = {
  m1: row([]),
  m3: row([]),
  m6: row([
    { ...first, depart: 614, minutes: 16 },
    { ...next, depart: 670, start: 682, finish: 717, minutes: 12 },
  ]),
}

function shift() {
  return {
    revision: 2,
    now: 540,
    schedule: baseline,
    geometry: {},
    undo: null,
    workers: ['m1', 'm3', 'm6'].map((id) => ({ id, name: id, mode: 'car', start: '09:00', end: '18:00' })),
    jobs: ['1046', '1047'].map((id, i) => ({
      id,
      proposed: i ? 'm6' : 'm1',
      owner: '',
      status: 'open',
      title: id,
      start: '10:30',
      end: '13:00',
    })),
  } as unknown as Shift
}

const mounts: ReturnType<typeof createRoot>[] = []
afterEach(() => {
  act(() => {
    for (const root of mounts.splice(0)) root.unmount()
  })
  vi.unstubAllGlobals()
  document.body.replaceChildren()
})

async function mount() {
  const s = shift()
  const send = vi.fn(async () => true)
  const fetch = vi.fn(async (path: string) => ({
    ok: true,
    json: async () =>
      path.includes('/options/')
        ? { revision: 2, refused: { m3: 'Нет навыка' }, choices: [{ worker: 'm6', arrival: '10:30' }] }
        : { revision: 2, schedule: preview, geometry: {} },
  }))
  vi.stubGlobal('fetch', fetch)
  const node = document.createElement('div')
  document.body.appendChild(node)
  const root = createRoot(node)
  mounts.push(root)
  await act(async () =>
    root.render(
      <Schedule
        s={s}
        job={s.jobs[0]}
        choose={vi.fn()}
        send={send}
        busy={false}
        field={vi.fn()}
        onPreview={vi.fn()}
      />,
    ),
  )
  const source = node.querySelector('[data-job="1046"]')!
  const person = (id: string) => node.querySelector('[data-worker="' + id + '"]')!
  const fire = async (target: Element, type: string) =>
    act(async () => {
      target.dispatchEvent(
        Object.assign(new Event(type, { bubbles: true, cancelable: true }), {
          clientX: 40,
          clientY: 45,
          dataTransfer: { setData: vi.fn(), setDragImage: vi.fn() },
        }),
      )
    })
  await fire(source, 'dragstart')
  return { node, source, person, send, fire }
}

it('keeps the drag source connected, shifts a later job on hover and waits for confirmation', async () => {
  const { node, source, person, send, fire } = await mount()
  await fire(person('m6'), 'dragover')
  expect(source.isConnected).toBe(true)
  expect(person('m6').querySelector('[data-job="1047"]')?.getAttribute('data-start')).toBe('11:22')
  expect(node.textContent).toContain('+22 мин')
  await fire(person('m6'), 'drop')
  await fire(source, 'dragend')
  expect(send).not.toHaveBeenCalled()
  expect(node.querySelector<HTMLButtonElement>('.cal-confirm button')?.disabled).toBe(true)
  const input = node.querySelector('input')!
  await act(async () => {
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value')!.set!.call(input, 'Ключи у Павла')
    input.dispatchEvent(new Event('input', { bubbles: true }))
  })
  await fire(node.querySelector('form')!, 'submit')
  expect(send).toHaveBeenCalledWith(
    'assign',
    { key: '1046', worker: 'm6', reason: 'Ключи у Павла' },
    expect.any(String),
  )
})

it('rejects a row without the requested skill without committing the assignment', async () => {
  const { node, person, send, fire } = await mount()
  await fire(person('m3'), 'dragover')
  await fire(person('m3'), 'drop')
  expect(node.querySelector('[role=alert]')?.textContent).toContain('Нет навыка')
  expect(node.querySelector('.cal-confirm')).toBeNull()
  expect(send).not.toHaveBeenCalled()
})
