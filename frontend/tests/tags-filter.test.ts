import { describe, expect, it } from 'vitest'

import {
  availableTags,
  engineerRowTags,
  groupedTags,
  matchesTagFilter,
  orderRowTags,
  orderStatus,
  ownTags,
  tagIndex,
  tagToken,
  toggledTag,
} from '../src/lists/tags-filter'
import type { Engineer, Order, Plan } from '../src/types'

const order = (id: string, extra: Partial<Order> = {}): Order =>
  ({
    id,
    external_id: id,
    address: 'г. Москва, улица 1, дом 2',
    address_normalized: 'улица 1, дом 2',
    district: 'Центр',
    lat: 55.7,
    lon: 37.6,
    geocode_quality: 'exact',
    skill: 'local',
    work_type: 'Подключение',
    description: '',
    duration_min: 60,
    window_start: '10:00',
    window_end: '12:00',
    priority: 'normal',
    priority_tier: 2,
    required_transport: null,
    attributes: {},
    ...extra,
  }) as Order

const engineer = (id: string, extra: Partial<Engineer> = {}): Engineer =>
  ({
    id,
    name: id,
    skills: ['local'],
    transport: 'car',
    shift_start: '09:00',
    shift_end: '18:00',
    start: { address: 'Офис', lat: 55.7, lon: 37.6 },
    ...extra,
  }) as Engineer

const plan = {
  id: 'p1',
  routes: [{ engineer_id: 'E1', stops: [{ order_id: 'O-1' }] }],
  unassigned: [],
} as unknown as Plan

const index = tagIndex([
  { tag: 'Срочно', targets: [{ target_kind: 'order', target_id: 'O-1' }] },
  { tag: 'Срочно', targets: [{ target_kind: 'order', target_id: 'O-2' }, { target_kind: 'engineer', target_id: 'E1' }] },
])

describe('preset tags', () => {
  it('takes skill, transport, district, work, priority and status from an order', () => {
    const row = orderRowTags(order('O-1', { required_transport: 'car', priority: 'urgent' }), plan)

    expect(row.map((tag) => tag.token)).toEqual([
      'skill:local',
      'transport:car',
      'district:центр',
      'work:подключение',
      'priority:urgent',
      'status:planned',
    ])
    expect(row.find((tag) => tag.token === 'priority:urgent')?.label).toBe('срочная')
  })

  it('takes skills and transport from an engineer', () => {
    const row = engineerRowTags(engineer('E1', { skills: ['local', 'emergency'], transport: 'foot' }))

    expect(row.map((tag) => tag.token)).toEqual(['skill:local', 'skill:emergency', 'transport:foot'])
  })

  it('states whether an order is planned, unplaced or cancelled', () => {
    expect(orderStatus(order('O-1'), plan)).toBe('planned')
    expect(orderStatus(order('O-2'), plan)).toBe('unplaced')
    expect(orderStatus(order('O-1', { attributes: { cancelled_at: '12:00' } }), plan)).toBe('cancelled')
  })
})

describe('own tags', () => {
  it('groups the same tag without regard to case and points it at its targets', () => {
    expect(ownTags(index, 'order', 'O-2').map((tag) => tag.label)).toEqual(['Срочно'])
    expect(ownTags(index, 'engineer', 'E1').map((tag) => tag.token)).toEqual(['own:срочно'])
  })

  it('adds own tags to the row after the preset ones', () => {
    expect(orderRowTags(order('O-1'), plan, index).map((tag) => tag.token)).toContain('own:срочно')
    expect(engineerRowTags(engineer('E1'), index).map((tag) => tag.token)).toContain('own:срочно')
  })
})

describe('tag filter', () => {
  const local = orderRowTags(order('O-1'), plan)

  it('keeps every row without a selection', () => {
    expect(matchesTagFilter(local, [])).toBe(true)
  })

  it('joins tags of different groups with AND', () => {
    expect(matchesTagFilter(local, ['skill:local', 'status:planned'])).toBe(true)
    expect(matchesTagFilter(local, ['skill:local', 'status:unplaced'])).toBe(false)
    expect(matchesTagFilter(local, ['skill:connection', 'status:planned'])).toBe(false)
  })

  it('joins tags of one group with OR', () => {
    expect(matchesTagFilter(local, ['skill:connection', 'skill:local'])).toBe(true)
  })

  it('filters by an own tag without regard to case', () => {
    const tagged = orderRowTags(order('O-1'), plan, index)

    expect(matchesTagFilter(tagged, ['own:СРОЧНО'])).toBe(true)
    expect(matchesTagFilter(tagged, ['own:другая'])).toBe(false)
  })

  it('toggles one tag and leaves the others in place', () => {
    expect(toggledTag(['skill:local'], 'status:planned')).toEqual(['skill:local', 'status:planned'])
    expect(toggledTag(['skill:local', 'status:planned'], 'skill:local')).toEqual(['status:planned'])
  })
})

describe('tag bar', () => {
  it('lists each tag once and keeps group order', () => {
    const rows = [orderRowTags(order('O-1', { required_transport: 'car' }), plan), orderRowTags(order('O-2', { required_transport: 'car' }), plan)]
    const tags = availableTags(rows)

    expect(tags.filter((tag) => tag.token === 'transport:car')).toHaveLength(1)
    expect(groupedTags(tags).map(([group]) => group)).toEqual(['skill', 'transport', 'district', 'work', 'priority', 'status'])
  })

  it('builds a token from a group and a value', () => {
    expect(tagToken('district', ' Центр ')).toBe('district:центр')
  })
})
