import { describe, expect, it } from 'vitest'

import { operationId } from '../src/api'
import { VARIANT_ORDER } from '../src/labels'
import { expectedVariants } from '../src/usePlanningRequests'

describe('expected plan variants', () => {
  it('waits for every variant of a new automatic plan', () => {
    expect(expectedVariants('auto', false)).toEqual(VARIANT_ORDER)
  })

  it('waits for the two solver runs when the day continues automatically', () => {
    expect(expectedVariants('auto', true)).toEqual(['min_engineers', 'min_distance'])
  })

  it('waits for the chosen objective alone', () => {
    expect(expectedVariants('min_distance', false)).toEqual(['min_distance'])
    expect(expectedVariants('balanced', true)).toEqual(['balanced'])
  })
})

describe('operation id', () => {
  it('does not need crypto.randomUUID, which plain http pages lack', () => {
    const original = crypto.randomUUID
    Object.defineProperty(crypto, 'randomUUID', { value: undefined, configurable: true })
    try {
      const first = operationId()
      expect(first).toMatch(/^[0-9a-f]{32}$/)
      expect(operationId()).not.toBe(first)
    } finally {
      Object.defineProperty(crypto, 'randomUUID', { value: original, configurable: true })
    }
  })
})
