// @vitest-environment jsdom
import { expect, it } from 'vitest'
import { groundTransitAttribution } from '../src/map/groundTransitAttribution'
import { tr } from '../src/i18n/i18n'

it('credits Moscow ground data and its license only when bus or tram results are shown', () => {
  const bus = { E1: { trips: [[{ mode: 'bus', path: [[55.7, 37.7], [55.8, 37.8]] as [number, number][] }]] } }
  const credit = groundTransitAttribution(bus, tr)
  expect(credit).toContain('https://data.mos.ru/')
  expect(credit).toContain('https://creativecommons.org/licenses/by/4.0/')
  expect(credit).toContain('60661-60666')
  expect(credit).toContain('11.08.2026')
  expect(credit).toContain('расписание сжато в дневные интервалы')
  expect(groundTransitAttribution({ E1: { trips: [[{ mode: 'tram', path: [] }]] } }, tr)).toContain('data.mos.ru')
  expect(groundTransitAttribution({ E1: { trips: [[{ mode: 'metro', path: [] }]] } }, tr)).toBe('')
  expect(groundTransitAttribution({}, tr)).toBe('')
})

it('escapes translated text before Leaflet inserts attribution markup', () => {
  const trips = { E1: { trips: [[{ mode: 'bus', path: [] }]] } }
  const credit = groundTransitAttribution(trips, () => '<script>unsafe</script>')
  expect(credit).toContain('&lt;script&gt;unsafe&lt;/script&gt;')
  expect(credit).not.toContain('<script>')
})
