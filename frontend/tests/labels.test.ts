import { afterEach, describe, expect, it } from 'vitest'

import { setLang } from '../src/i18n/i18n'
import ru from '../src/i18n/ui/labels.ru.json'
import en from '../src/i18n/ui/labels.en.json'
import {
  CANDIDATE_REASON,
  COLOR_MODE_RU,
  EVENT_KIND_TITLE,
  humanizeCodes,
  km,
  MINE_TITLE,
  OBJECTIVE_LABEL,
  REASON_LABEL,
  SCHEDULE_VIEWS,
  shiftedVisits,
  shortReason,
  signed,
  SKILL_RU,
  SKILL_SHORT,
  TIER_LABEL,
  TIER_NAME,
  TRANSPORT_RU,
  VARIANT_NOTE,
  VARIANT_TITLE,
} from '../src/labels'
import { describeAssignment, planEventMessage } from '../src/plan-session'
import { formatMinutes } from '../src/time'
import type { Candidate, Order, Plan, VariantKey } from '../src/types'

const VARIANT_KEYS: VariantKey[] = ['min_engineers', 'min_distance', 'balanced', 'rating_priority']

const ORDER = { skill: 'emergency', required_transport: null, window_start: '09:00', window_end: '12:00', duration_min: 40 } as unknown as Order

const plain = (text: string) => text.replace(/[  ]/g, ' ')

const shifted = (count: number) => ({ shifted: Array.from({ length: count }, () => 'V') }) as unknown as Candidate

const EMPTY_PLAN = { routes: [] } as unknown as Plan

afterEach(() => {
  setLang('ru')
})

describe('labels in Russian', () => {
  it('keeps the texts the interface showed before translation', () => {
    expect({ ...SKILL_RU }).toEqual({ local: 'Локальные работы', connection: 'Подключение и дозаказы', emergency: 'Аварийные работы' })
    expect({ ...TRANSPORT_RU }).toEqual({ car: 'автомобиль', foot: 'пешком', bike: 'велосипед', public: 'общественный транспорт' })
    expect({ ...SKILL_SHORT }).toEqual({ local: 'локальные', connection: 'подключение', emergency: 'авария' })
    expect({ ...TIER_LABEL }).toEqual({ 1: 'Аварии и срочные', 2: 'Подключения', 3: 'Ремонт и дозаказ' })
    expect({ ...TIER_NAME }).toEqual({ 1: 'аварии', 2: 'подключения', 3: 'ремонт' })
    expect({ ...COLOR_MODE_RU }).toEqual({ engineer: 'По инженерам', office: 'По офисам', transport: 'По транспорту' })
    expect(SCHEDULE_VIEWS).toEqual([['gantt', 'Диаграмма'], ['routes', 'Маршруты'], ['both', 'Обе']])
    expect(MINE_TITLE).toBe('Мой вариант')
    expect(EVENT_KIND_TITLE.urgent_order).toBe('Авария')
    expect(EVENT_KIND_TITLE.engineer_delayed).toBe('Задержка')
    expect(REASON_LABEL.CAPACITY).toBe('Не удалось разместить в этом расчёте')
    expect(REASON_LABEL.MANUAL).toBe('Снята с маршрута вручную')
    expect(CANDIDATE_REASON.LUNCH).toBe('не встанет обед')
    expect({ ...OBJECTIVE_LABEL }).toEqual({ auto: 'Автоматически', min_engineers: 'Меньше инженеров', min_distance: 'Меньший пробег', balanced: 'Ровная загрузка', rating_priority: 'Приоритет рейтинга' })
    expect(VARIANT_NOTE.min_distance).toBe('цель: короче маршруты')
  })

  it('builds sentences with numbers, codes and windows', () => {
    expect([1, 3, 5, 21].map((count) => shiftedVisits(shifted(count)))).toEqual(['сдвинет 1 визит', 'сдвинет 3 визита', 'сдвинет 5 визитов', 'сдвинет 21 визит'])
    expect(shiftedVisits(shifted(0))).toBe('без сдвигов')
    expect(shortReason('NO_SKILL', ORDER)).toBe('Ни у одного инженера на смене нет навыка «аварийные работы».')
    expect(shortReason('NO_TRANSPORT', ORDER)).toBe('Заявке нужен транспорт «любой», а у инженеров с нужным навыком его нет.')
    expect(shortReason('SHIFT_MISMATCH', ORDER)).toBe('Окно 09:00-12:00 и 40 мин работы не укладываются в смены подходящих инженеров.')
    expect(humanizeCodes('Нужен навык «connection» и транспорт «bike»')).toBe('Нужен навык «Подключение и дозаказы» и транспорт «велосипед»')
    expect(describeAssignment('V-1', null, EMPTY_PLAN, [])).toBe('V-1 снята с маршрута.')
    expect(describeAssignment('V-1', 'E01', EMPTY_PLAN, [])).toBe('V-1 передана E01.')
    expect(planEventMessage(new Error('422: Field required'))).toBe('сервис не принимает такое событие')
    expect([45, 80, 120].map((value) => plain(formatMinutes(value)))).toEqual(['45 мин', '1 ч 20 мин', '2 ч'])
  })

  it('formats kilometres and signed differences as before', () => {
    expect([km(143.0, 1), km(1234.56), signed(-12.4), signed(7, 0), signed(0.01)].map(plain)).toEqual(['143,0', '1 234,6', '−12,4', '+7', '±0'])
  })
})

describe('labels in English', () => {
  it('switches every map, sentence and number to English', () => {
    setLang('en')

    expect(SKILL_RU.connection).toBe('Connection and add-ons')
    expect(TRANSPORT_RU.public).toBe('public transport')
    expect(TIER_LABEL[3]).toBe('Repair and add-ons')
    expect(OBJECTIVE_LABEL.min_engineers).toBe('Fewer engineers')
    expect(VARIANT_TITLE.reserve).toBe('With an emergency reserve')
    expect(REASON_LABEL.SHIFT_MISMATCH).toBe('The window does not fit the shifts')
    expect(SCHEDULE_VIEWS).toEqual([['gantt', 'Chart'], ['routes', 'Routes'], ['both', 'Both']])
    expect(MINE_TITLE).toBe('My variant')
    expect([1, 2].map((count) => shiftedVisits(shifted(count)))).toEqual(['moves 1 visit', 'moves 2 visits'])
    expect(shortReason('UNREACHABLE', ORDER)).toBe('The address is too far: no suitable engineer reaches it by 12:00.')
    expect(shortReason('NO_SKILL', ORDER)).toBe('No engineer on shift has the skill "emergency work".')
    expect(shortReason('NO_TRANSPORT', ORDER)).toBe('The order needs transport "any", and no engineer with the skill has it.')
    expect(describeAssignment('V-1', null, EMPTY_PLAN, [])).toBe('V-1 removed from the route.')
    expect([km(1234.56), signed(-12.4)]).toEqual(['1,234.6', '−12.4'])
    expect(plain(formatMinutes(80))).toBe('1 hr 20 min')
  })
})

describe('label sets', () => {
  it('lists rating priority as the last objective', () => {
    expect(Object.keys(OBJECTIVE_LABEL)).toEqual(['auto', 'min_engineers', 'min_distance', 'balanced', 'rating_priority'])
  })

  it('names every variant and the reserve card in both languages', () => {
    for (const lang of ['ru', 'en'] as const) {
      setLang(lang)
      for (const key of [...VARIANT_KEYS, 'reserve']) {
        expect(VARIANT_TITLE[key]).toMatch(/^[^.]+$/)
        expect(VARIANT_NOTE[key]).toMatch(/^[^.]+$/)
      }
    }
  })

  it('names the reasons of a required order without room and of a postponed order', () => {
    const labels = REASON_LABEL as Record<string, string>
    const russian = [labels.REQUIRED_CONFLICT, labels.POSTPONED]
    setLang('en')
    const english = [labels.REQUIRED_CONFLICT, labels.POSTPONED]

    expect(russian).toEqual(['Обязательной заявке не хватило места', 'Заявка отложена'])
    expect(english).toEqual(['No room for a required order', 'Order postponed'])
  })

  it('has the same keys and no long dashes in both dictionaries', () => {
    expect(Object.keys(en).sort()).toEqual(Object.keys(ru).sort())
    expect([...Object.values(ru), ...Object.values(en)].filter((text) => /[–—]/.test(text))).toEqual([])
  })
})
