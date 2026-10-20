import { afterEach, describe, expect, it } from 'vitest'

import { newestSavedId, routesCsv } from '../src/file/project-files'
import { setLang } from '../src/i18n/i18n'
import type { Plan, SavedPlan, Scenario } from '../src/types'

const scenario = {
  engineers: [{ id: 'e1', name: 'Иванов' }],
  orders: [{ id: 'o1', address: 'Тверская, 1; кв. "5"', window_start: '09:00', window_end: '12:00' }],
} as unknown as Scenario

const plan = {
  routes: [
    {
      engineer_id: 'e1',
      stops: [{ order_id: 'o1', arrival: '09:10', start: '09:10', finish: '10:00', travel_km: 3.25 }],
    },
    {
      engineer_id: 'e2',
      stops: [{ order_id: 'o9', arrival: '11:00', start: '11:05', finish: '12:00', travel_km: 12 }],
    },
  ],
} as unknown as Plan

afterEach(() => setLang('ru'))

describe('routesCsv', () => {
  it('starts with a BOM so Excel reads Cyrillic as UTF-8', () => {
    expect(routesCsv(plan, scenario).startsWith('﻿Инженер;')).toBe(true)
  })

  it('writes one row per visit with a decimal comma and quoted cells', () => {
    const [, row, unknown] = routesCsv(plan, scenario).split('\r\n')

    expect(row).toBe('Иванов;1;o1;"Тверская, 1; кв. ""5""";09:00-12:00;09:10;09:10;10:00;3,3')
    expect(unknown).toBe('e2;1;o9;;;11:00;11:05;12:00;12,0')
  })

  it('keeps a cell that looks like a formula as text', () => {
    const risky = { ...scenario, engineers: [{ id: 'e1', name: '=HYPERLINK("x")' }] } as unknown as Scenario

    expect(routesCsv(plan, risky).split('\r\n')[1]).toMatch(/^"'=HYPERLINK\(""x""\)";1;/)
  })

  it('names the columns in the interface language', () => {
    setLang('en')

    expect(routesCsv(plan, scenario).split('\r\n')[0]).toBe('﻿Engineer;Visit;Order;Address;Window;Arrival;Start;Finish;Km on the way')
  })
})

describe('newestSavedId', () => {
  const saved = (id: string, name: string, saved_at: string) => ({ id, name, saved_at }) as SavedPlan

  it('picks the latest entry with that name', () => {
    const items = [saved('s1', 'Утро', '2026-10-20T07:00:00'), saved('s3', 'Утро', '2026-10-20T09:00:00'), saved('s2', 'Вечер', '2026-10-20T10:00:00')]

    expect(newestSavedId(items, 'Утро')).toBe('s3')
  })

  it('returns null when no entry has that name', () => {
    expect(newestSavedId([saved('s1', 'Утро', '2026-10-20T07:00:00')], 'Вечер')).toBeNull()
  })
})
