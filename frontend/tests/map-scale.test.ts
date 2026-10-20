import { describe, expect, it } from 'vitest'

import { niceMeters, scaleBar, scaleLabel } from '../src/map-scale'

const plain = (text: string) => text.replace(/\s/g, ' ')

describe('map scale', () => {
  it('rounds down to 1, 2 or 5 times a power of ten', () => {
    expect(niceMeters(1234)).toBe(1000)
    expect(niceMeters(4999)).toBe(2000)
    expect(niceMeters(5000)).toBe(5000)
    expect(niceMeters(87)).toBe(50)
  })

  it('labels meters below a kilometer and kilometers from one', () => {
    expect(plain(scaleLabel(500))).toBe('500 м')
    expect(plain(scaleLabel(1000))).toBe('1 км')
    expect(plain(scaleLabel(2000))).toBe('2 км')
  })

  it('shortens the bar to the rounded distance', () => {
    expect(scaleBar(4000, 100)).toMatchObject({ px: 50 })
    expect(plain(scaleBar(4000, 100).label)).toBe('2 км')
    expect(scaleBar(0, 100)).toEqual({ px: 0, label: '' })
  })
})
