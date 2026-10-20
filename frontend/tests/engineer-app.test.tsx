import { afterEach, describe, expect, it, vi } from 'vitest'
import { fixture } from '../src/data/fixture-transport'
import type { Route, Visit } from '../src/kernel/types'
import { canPress, currentIndex, dayRows, lateMinutes, latestDay, nextDay, routeChanges, shiftOf, stampFor, steps, type Marks } from '../src/plugins/engineer-app/engineer-day'
import { createMarkStore, pushFieldEvents, statusEvent } from '../src/plugins/engineer-app/field'
import { KernelError } from '../src/kernel/client'

function visit(orderId: string, depart: number): Visit {
  return { order_id: orderId, depart, arrive: depart + 20, start: depart + 20, finish: depart + 80, travel_min: 20, travel_m: 5000, frozen: false, finished: false }
}

const ROUTE: Route = {
  engineer_id: 'E1',
  visits: [visit('A', 540), visit('B', 640), visit('C', 740)],
  end: 820,
  break_span: null,
  distance_m: 15000,
  travel_min: 60,
  work_min: 180,
  wait_min: 0,
}

function sent(atS: number) {
  return { atS, requestId: `r${atS}`, state: 'sent' as const }
}

function stepStates(marks: Marks) {
  const rows = dayRows(ROUTE, [], undefined, marks)
  return steps(rows[currentIndex(rows)]).map((step) => step.state)
}

afterEach(() => {
  vi.unstubAllGlobals()
  vi.restoreAllMocks()
})

describe('engineer day steps', () => {
  it('opens only the next step of the current order', () => {
    expect(stepStates({})).toEqual(['next', 'later', 'later'])
    expect(stepStates({ A: { departed: sent(32400) } })).toEqual(['done', 'next', 'later'])
    expect(stepStates({ A: { departed: sent(32400), arrived: sent(33000) } })).toEqual(['done', 'done', 'next'])
  })

  it('holds the next steps while a step is sending or failed', () => {
    expect(stepStates({ A: { departed: { atS: 1, requestId: 'r', state: 'sending' } } })).toEqual(['sending', 'later', 'later'])
    expect(stepStates({ A: { departed: { atS: 1, requestId: 'r', state: 'failed' } } })).toEqual(['failed', 'later', 'later'])
  })

  it('moves to the next order only after a confirmed finish', () => {
    const finishedA = { A: { departed: sent(1), arrived: sent(2), finished: sent(3) } }
    expect(currentIndex(dayRows(ROUTE, [], undefined, finishedA))).toBe(1)

    const actual = { ...ROUTE, visits: [{ ...visit('A', 540), finished: true }, visit('B', 640)] }
    const rows = dayRows(ROUTE, [], actual, {})
    expect(rows.map((row) => row.finished)).toEqual([true, false, false])
    expect(currentIndex(rows)).toBe(1)
  })

  it('does not complete planned visits or interrupted attempts', () => {
    expect(dayRows(ROUTE, [], ROUTE, {}).map((row) => row.finished)).toEqual([false, false, false])
    expect(dayRows(ROUTE, [], undefined, {}, { order_id: 'A', status: 'interrupted', t_s: 40000 })[0].finished).toBe(false)
  })

  it('restores only the confirmed field stages without local marks', () => {
    const [row] = dayRows(ROUTE, [], undefined, {}, { order_id: 'A', status: 'arrived', t_s: 40000 })
    expect(steps(row).map((step) => step.state)).toEqual(['done', 'done', 'next'])
  })

  it('restores each confirmed time from the current unfinished actual attempt', () => {
    const actual = { ...ROUTE, visits: [{ ...visit('A', 540), depart: 600, arrive: 630 }] }
    const [row] = dayRows(ROUTE, [], actual, {}, { order_id: 'A', status: 'arrived', t_s: 630 * 60 })

    expect(steps(row).map((step) => [step.state, step.minute])).toEqual([['done', 600], ['done', 630], ['next', 620]])
  })

  it('stamps a press at the day clock and never before the last press', () => {
    expect(stampFor(50000, {})).toBe(50000)
    expect(stampFor(50000, { A: { departed: sent(50000) } })).toBe(50001)
  })

  it('never creates a timestamp outside the day after its last second', () => {
    expect(stampFor(86399, {})).toBe(86399)
    expect(stampFor(86399, { A: { departed: sent(86399) } })).toBeNull()
    expect(stampFor(86400, {})).toBeNull()
    expect(stampFor(86399, {}, 86399)).toBeNull()
    expect(canPress(86400, null)).toBe(false)
  })

  it('offers the first planned day after the ended day', () => {
    const tree = structuredClone(fixture('kernel.tree'))
    const node = tree.folders.flatMap((folder) => folder.days).find((day) => day.plans.length > 0)!
    const withDate = (id: string, date: string) => ({ ...node, day: { ...node.day, id, date } })
    tree.folders = [{ name: null, days: [withDate('later', '2026-10-22'), withDate('ended', '2026-10-20'), withDate('next', '2026-10-21')] }]

    expect(nextDay(tree, '2026-10-20')).toBe('next')
    expect(nextDay(tree, '2026-10-22')).toBeNull()
    tree.folders[0].days[2].plans = []
    expect(nextDay(tree, '2026-10-20')).toBe('later')
  })

  it('opens the steps only once the day clock reaches the shift start', () => {
    const shift = { start: 600, end: 1320 }
    expect(canPress(8 * 3600, shift)).toBe(false)
    expect(canPress(10 * 3600, shift)).toBe(true)
    expect(canPress(null, shift)).toBe(false)
    expect(canPress(8 * 3600, null)).toBe(true)
  })

  it('counts the delay of a job the engineer has not reached by the planned arrival', () => {
    const [first] = dayRows(ROUTE, [], undefined, {})
    expect(lateMinutes(first, 560 * 60)).toBe(0)
    expect(lateMinutes(first, 649 * 60)).toBe(89)
    expect(lateMinutes({ ...first, marks: { arrived: sent(600 * 60) } }, 649 * 60)).toBe(0)
  })

  it('reads the contract shift before the remaining route window', () => {
    const engineer = { id: 'E1', name: 'E1', mode: 'car', vehicle_id: null, start: null, ready_at: 847, window: { start: 847, end: 1320 } }
    expect(shiftOf({ ...engineer, fields: { shift_start: 600, shift_end: 1320 } })).toEqual({ start: 600, end: 1320 })
    expect(shiftOf({ ...engineer, fields: { shift_start: '10:00', shift_end: '22:00' } })).toEqual({ start: 600, end: 1320 })
    expect(shiftOf({ ...engineer, fields: {} })).toEqual({ start: 847, end: 1320 })
  })
})

describe('field marks', () => {
  it('does not send or persist an out-of-day timestamp', async () => {
    const send = vi.fn()
    const store = createMarkStore('midnight.E1', send)
    await store.press('A', 'departed', 86400)
    expect(send).not.toHaveBeenCalled()
    expect(store.marks()).toEqual({})
  })

  it('sends a repeated press once and retries a failed one with the same request', async () => {
    const send = vi.fn().mockRejectedValueOnce(new Error('offline')).mockResolvedValue(undefined)
    const store = createMarkStore('demo.E1', send)

    await Promise.all([store.press('A', 'departed', 100), store.press('A', 'departed', 105)])
    expect(send).toHaveBeenCalledTimes(1)
    expect(store.marks().A.departed?.state).toBe('failed')

    await store.press('A', 'departed', 200)
    await store.press('A', 'departed', 300)
    expect(send).toHaveBeenCalledTimes(2)
    expect(send.mock.calls[1]).toEqual(send.mock.calls[0])
    expect(store.marks().A.departed?.state).toBe('sent')
  })

  it('keeps the server reason of a rejected push', async () => {
    const reason = { key: 'engineer-link.token.missing', params: {} }
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ detail: { reasons: [reason], violations: [] } }), { status: 422 })))

    const error = await pushFieldEvents('demo', [], 'r1', 'f'.repeat(64)).catch((caught: unknown) => caught)

    expect(error).toBeInstanceOf(KernelError)
    expect((error as KernelError).status).toBe(422)
    expect((error as KernelError).reasons).toEqual([reason])
  })

  it('keeps the failure reason on the failed mark', async () => {
    const reason = { key: 'field-http.unknown-order', params: { order: 'A' } }
    const store = createMarkStore('demo.E2', vi.fn().mockRejectedValue(new KernelError(422, { reasons: [reason] })))

    await store.press('A', 'departed', 100)

    expect(store.marks().A.departed?.reason).toEqual(reason)
  })

  it('builds the field-http status event', () => {
    expect(statusEvent('E1', 'A', 'arrived', 3600)).toEqual({ type: 'status', engineer_id: 'E1', order_id: 'A', status: 'arrived', at_s: 3600 })
  })
})

describe('route changes', () => {
  const visits = fixture('kernel.compare').visits

  it('names what the event changed for one engineer', () => {
    expect(routeChanges(visits, 'E07').map((change) => [change.orderId, change.kind])).toEqual([['SOS-1407', 'added']])
    expect(routeChanges(visits, 'E10').map((change) => [change.orderId, change.kind])).toEqual([['V-002', 'added']])
    expect(routeChanges(visits, 'E02').map((change) => change.kind).sort()).toEqual(['removed', 'shifted'])
    expect(routeChanges(visits, 'E01')).toEqual([])
  })

  it('takes the latest day of the tree when the link names none', () => {
    expect(latestDay(fixture('kernel.tree'))).not.toBeNull()
    expect(latestDay({ folders: [] })).toBeNull()
  })

  it('prefers a running day over any later day that is not running', () => {
    const node = (id: string, date: string, fields: Record<string, unknown>) => ({ day: { id, date, title: id, folder: null, fields, run_of: null }, plans: [] })
    const days = [node('old', '2026-10-18', { clock_s: 1 }), node('running', '2026-10-19', { clock_s: 28800 }), node('fresh', '2026-10-19', {})]

    expect(latestDay({ folders: [{ name: null, days: [...days, node('next', '2026-10-20', {})] }] })).toBe('running')
    expect(latestDay({ folders: [{ name: null, days: [node('a', '2026-10-18', {}), node('b', '2026-10-20', {})] }] })).toBe('b')
  })
})
