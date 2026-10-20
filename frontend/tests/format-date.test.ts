import { describe, expect, it } from 'vitest'
import { formatDate } from '../src/i18n/format'

describe('formatDate', () => {
  it('formats ISO and dotted day dates the same way', () => {
    expect(formatDate('29.09.2026')).toBe(formatDate('2026-09-29'))
  })

  it('returns an unparseable date as text instead of throwing', () => {
    expect(formatDate('не дата')).toBe('не дата')
  })
})
