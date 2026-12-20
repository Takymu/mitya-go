import { describe, expect, it } from 'vitest'

import { ratingScore } from '../src/components/Stage2Details'

describe('rating score on screen', () => {
  it('never rounds a score up across a tier threshold', () => {
    expect(ratingScore(4.296)).toBe('4.29')
  })

  it('keeps a score that sits exactly on the threshold', () => {
    expect(ratingScore(4.3)).toBe('4.30')
  })
})
