import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MAX_VERTICES, parseZone, zoneFeed, type Zone, type ZoneArgs } from '../src/plugins/reachability/reachability'

const ANSWER = {
  engineer_id: 'E07',
  budget_min: 30,
  title: { key: 'reachability.zone', params: { name: 'Инженер 07', minutes: 30 } },
  origin: { lat: 55.7, lon: 37.7, address: null },
  since: 847,
  orders: [
    { order_id: 'V-010', minutes: 6 },
    { order_id: 'V-002', minutes: 21 },
  ],
  isochrone: [
    [55.72, 37.7],
    [55.7, 37.73],
    [55.68, 37.7],
    [55.7, 37.67],
  ],
  reason: null,
}

function args(at: number): ZoneArgs {
  return { day_id: 'demo', plan_id: 'p-0102', at, engineer_id: 'E07' }
}

function deferred() {
  let resolve: (value: unknown) => void = () => undefined
  const promise = new Promise<unknown>((done) => {
    resolve = done
  })
  return { promise, resolve }
}

describe('parseZone', () => {
  it('reads a well-formed answer', () => {
    expect(parseZone(ANSWER)).toEqual({
      engineer_id: 'E07',
      title: ANSWER.title,
      polygon: ANSWER.isochrone,
      orders: ANSWER.orders,
      reason: null,
    })
  })

  it('keeps the reason of a zone the kernel could not build', () => {
    const reason = { key: 'reachability.no-start', params: {} }

    expect(parseZone({ ...ANSWER, isochrone: [], orders: [], reason })).toMatchObject({ polygon: [], reason })
  })

  it.each([
    ['not an object', 'zone'],
    ['no engineer', { ...ANSWER, engineer_id: 7 }],
    ['a vertex that is not a pair', { ...ANSWER, isochrone: [[55.7, 37.7, 1]] }],
    ['a vertex that is not a number', { ...ANSWER, isochrone: [['55.7', 37.7]] }],
    ['an order without minutes', { ...ANSWER, orders: [{ order_id: 'V-010' }] }],
    ['a title that is not a message', { ...ANSWER, title: 'zone' }],
  ])('drops an answer with %s', (_, raw) => {
    expect(parseZone(raw)).toBeNull()
  })

  it('drops an answer with more vertices than the limit', () => {
    const isochrone = Array.from({ length: MAX_VERTICES + 1 }, () => [55.7, 37.7])

    expect(parseZone({ ...ANSWER, isochrone })).toBeNull()
    expect(parseZone({ ...ANSWER, isochrone: isochrone.slice(1) })).not.toBeNull()
  })

  it.each([
    [91, 37.7],
    [-91, 37.7],
    [55.7, 181],
    [55.7, Number.NaN],
  ])('drops an answer with the vertex %s, %s out of range', (lat, lon) => {
    expect(parseZone({ ...ANSWER, isochrone: [[lat, lon]] })).toBeNull()
  })
})

describe('zoneFeed', () => {
  beforeEach(() => {
    vi.useFakeTimers()
  })

  afterEach(() => {
    vi.useRealTimers()
  })

  it('asks at most once per gap while the cursor moves', async () => {
    const ask = vi.fn(() => new Promise<unknown>(() => undefined))
    const feed = zoneFeed(ask, () => undefined)

    feed.want(args(600))
    await vi.advanceTimersByTimeAsync(0)
    feed.want(args(601))
    feed.want(args(602))
    await vi.advanceTimersByTimeAsync(200)

    expect(ask.mock.calls).toEqual([[args(600)]])
    await vi.advanceTimersByTimeAsync(50)
    expect(ask.mock.calls).toEqual([[args(600)], [args(602)]])
  })

  it('drops a late answer for an earlier minute', async () => {
    const first = deferred()
    const second = deferred()
    const ask = vi.fn().mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise)
    const shown: (Zone | null)[] = []
    const feed = zoneFeed(ask, (zone) => shown.push(zone))

    feed.want(args(600))
    await vi.advanceTimersByTimeAsync(0)
    feed.want(args(660))
    await vi.advanceTimersByTimeAsync(250)
    second.resolve({ ...ANSWER, since: 900 })
    await vi.advanceTimersByTimeAsync(0)
    first.resolve({ ...ANSWER, engineer_id: 'E99' })
    await vi.advanceTimersByTimeAsync(0)

    expect(shown.map((zone) => zone?.engineer_id)).toEqual(['E07'])
  })

  it('clears the zone at once when nothing is wanted and ignores answers after that', async () => {
    const first = deferred()
    const shown: (Zone | null)[] = []
    const feed = zoneFeed(() => first.promise, (zone) => shown.push(zone))

    feed.want(args(600))
    await vi.advanceTimersByTimeAsync(0)
    feed.want(null)
    first.resolve(ANSWER)
    await vi.advanceTimersByTimeAsync(0)

    expect(shown).toEqual([null])
  })

  it('shows nothing when the kernel refuses', async () => {
    const shown: (Zone | null)[] = []
    const feed = zoneFeed(() => Promise.reject(new Error('422')), (zone) => shown.push(zone))

    feed.want(args(600))
    await vi.advanceTimersByTimeAsync(0)

    expect(shown).toEqual([null])
  })
})
