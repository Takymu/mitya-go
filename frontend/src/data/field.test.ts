import { expect, it, vi } from 'vitest'

import type { FieldMark, FieldView } from '../kernel/types'
import { fixtureTransport } from './fixture-transport'
import { createDataStore, type Transport } from './store'

it('reads past 500 GPS marks without losing a shared timestamp or a slower engineer', async () => {
  const mark = (t_s: number, lat: number): FieldMark => ({ t_s, lat, lon: 37, accuracy_m: null, speed_kmh: null })
  const tracks = {
    fast: [mark(0, 55), ...Array.from({ length: 1002 }, (_, index) => mark(Math.floor(index / 2) + 1, 55 + index / 10000))],
    slow: [mark(10, 56), mark(900, 57)],
  }
  const query = vi.fn(async (_name: string, args: Record<string, unknown>): Promise<FieldView> => ({
    engineers: Object.fromEntries(Object.entries(tracks).map(([id, marks]) => {
      const page = marks.filter((point) => args.since_s == null || point.t_s > Number(args.since_s)).slice(0, Number(args.limit_per_engineer ?? 500))
      return [id, { engineer_id: id, marks: page, last_mark_s: page.at(-1)?.t_s ?? null, status: null }]
    })),
  }))
  const store = createDataStore(fixtureTransport({ query: query as Transport['query'] }))

  const initial = await store.load('kernel.field', { day_id: 'demo' })

  expect(initial.data?.engineers.fast.last_mark_s).toBe(501)
  expect(initial.data?.engineers.fast.marks).toEqual(tracks.fast.slice(-500))
  expect(initial.data?.engineers.slow.marks).toEqual(tracks.slow)
  expect(query).toHaveBeenCalledWith('kernel.field', expect.objectContaining({ since_s: 249 }))

  tracks.fast.push(mark(502, 58))
  store.refresh('kernel.field', { day_id: 'demo' })
  const refreshed = await store.load('kernel.field', { day_id: 'demo' })

  expect(refreshed.data?.engineers.fast.last_mark_s).toBe(502)
  expect(refreshed.data?.engineers.fast.marks.at(-1)?.lat).toBe(58)
})
