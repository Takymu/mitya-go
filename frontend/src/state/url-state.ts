import type { UrlState } from '../kernel/types'

const OWN_KEYS = ['day', 'plan', 'orders', 'engineers', 'at', 'page']
const ID = /^(?!\.{1,2}$)[A-Za-z0-9_.:-]{1,80}$/
const PAGE = /^[a-z][a-z0-9]*(-[a-z0-9]+)*\.[a-z][a-z0-9-]*$/
const MINUTE = /^\d{1,4}$/
const MAX_IDS = 50
const DAY_MINUTES = 1440

export function readUrlState(search: string): UrlState {
  const params = new URLSearchParams(search)

  return {
    day: validId(params.get('day')),
    plan: validId(params.get('plan')),
    selection: {
      orders: validIds(params.get('orders')?.split(',') ?? []),
      engineers: validIds(params.get('engineers')?.split(',') ?? []),
    },
    at: validMinute(parseMinute(params.get('at'))),
    page: validPage(params.get('page')),
  }
}

export function writeUrlState(state: UrlState, current = ''): string {
  const own = [
    ['day', validId(state.day)],
    ['plan', validId(state.plan)],
    ['orders', validIds(state.selection.orders).join(',')],
    ['engineers', validIds(state.selection.engineers).join(',')],
    ['at', minuteText(validMinute(state.at))],
    ['page', validPage(state.page)],
  ]
  const others = new URLSearchParams(current)
  for (const key of OWN_KEYS) {
    others.delete(key)
  }

  const pairs = own.filter(([, value]) => value).map(([key, value]) => `${key}=${value}`)
  const rest = others.toString()
  if (rest !== '') {
    pairs.push(rest)
  }

  return pairs.length === 0 ? '' : `?${pairs.join('&')}`
}

function validId(value: string | null): string | null {
  return value !== null && isId(value) ? value : null
}

function validIds(values: string[]): string[] {
  return [...new Set(values.filter(isId))].slice(0, MAX_IDS)
}

function isId(value: string): boolean {
  return ID.test(value) && !(value in Object.prototype)
}

function parseMinute(text: string | null): number | null {
  return text !== null && MINUTE.test(text) ? Number(text) : null
}

function validMinute(value: number | null): number | null {
  return value !== null && Number.isInteger(value) && value >= 0 && value < DAY_MINUTES ? value : null
}

function minuteText(value: number | null): string {
  return value === null ? '' : String(value)
}

function validPage(value: string | null): string | null {
  return value !== null && PAGE.test(value) ? value : null
}
