import { expect, it } from 'vitest'

import { fixture } from './fixture-transport'
import { kernelDisplay } from './kernel-display'

it('uses calculated service duration and keeps the imported duration separately', () => {
  const view = fixture('kernel.plan')
  view.orders[0].fields.duration_min = 70
  view.orders[0].service_min = 94

  const order = kernelDisplay(view, null)!.scenario.orders[0]

  expect(order.duration_min).toBe(94)
  expect(order.base_duration_min).toBe(70)
})
