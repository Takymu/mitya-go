import { describe, expect, it } from 'vitest'

import { closeTab, homeHolds, inspectedItem, rememberTab, tabKey, type InspectorItem } from '../src/inspector/inspector-tabs'

const order = (id: string): InspectorItem => ({ kind: 'order', id })
const engineer = (id: string): InspectorItem => ({ kind: 'engineer', id })

describe('inspector tabs', () => {
  it('keeps one tab per item', () => {
    expect(rememberTab([order('A')], order('A'))).toEqual([order('A')])
  })

  it('tells an order from an engineer with the same id', () => {
    expect(rememberTab([order('X')], engineer('X'))).toHaveLength(2)
  })

  it('lets the fifth tab push out the oldest one', () => {
    const tabs = rememberTab([order('A'), order('B'), engineer('C'), order('D')], order('E'))
    expect(tabs).toEqual([order('B'), engineer('C'), order('D'), order('E')])
  })

  it('moves to the right neighbour when the active tab closes', () => {
    const result = closeTab([order('A'), order('B'), order('C')], order('B'), order('B'))
    expect(result).toEqual({ tabs: [order('A'), order('C')], next: order('C') })
  })

  it('moves to the left neighbour when the last active tab closes', () => {
    expect(closeTab([order('A'), order('B')], order('B'), order('B')).next).toEqual(order('A'))
  })

  it('goes home when the only tab closes', () => {
    expect(closeTab([order('A')], order('A'), order('A'))).toEqual({ tabs: [], next: null })
  })

  it('keeps the active tab when another one closes', () => {
    expect(closeTab([order('A'), engineer('E')], order('A'), engineer('E'))).toEqual({ tabs: [engineer('E')], next: engineer('E') })
  })

  it('stays home when a history tab closes while home is open', () => {
    expect(closeTab([order('A'), order('B')], order('A'), null)).toEqual({ tabs: [order('B')], next: null })
  })

  it('keeps home open only over the item it was opened from', () => {
    const home = tabKey(order('A'))
    expect(homeHolds(home, order('A'))).toBe(true)
    expect(homeHolds(home, order('B'))).toBe(false)
    expect(homeHolds(home, engineer('A'))).toBe(false)
    expect(homeHolds(null, order('A'))).toBe(false)
  })

  it('reads the inspected item from the editor selection', () => {
    expect(inspectedItem({ orders: ['V-001'], engineers: [] })).toEqual(order('V-001'))
    expect(inspectedItem({ orders: [], engineers: ['E01'] })).toEqual(engineer('E01'))
    expect(inspectedItem({ orders: [], engineers: [] })).toBeNull()
  })
})
