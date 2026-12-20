import type { UrlState } from '../kernel/types'

export interface ListUrlState extends UrlState {
  tags: string[]
}

const OWN_KEYS = ['day', 'plan', 'orders', 'engineers', 'at', 'page', 'tag']
const ID = /^(?!\.{1,2}$)[A-Za-z0-9_.:-]{1,80}$/
const PAGE = /^[a-z][a-z0-9]*(-[a-z0-9]+)*\.[a-z][a-z0-9-]*$/
const MINUTE = /^\d{1,4}$/
const MAX_IDS = 50
const MAX_TAGS = 50
const MAX_TAG_LENGTH = 80
const DAY_MINUTES = 1440
const TAG_GROUPS = new Set(['skill', 'transport', 'district', 'work', 'priority', 'status', 'own'])
const CONTROL = /[\u0000-\u001f\u007f-\u009f]/

export function readUrlState(search: string): ListUrlState {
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
    tags: validTags(params.getAll('tag')),
  }
}

export function writeUrlState(state: UrlState & { tags?: readonly string[] }, current = ''): string {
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
  for (const tag of validTags(state.tags ?? [])) {
    pairs.push(`tag=${encodeURIComponent(tag)}`)
  }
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

function validTags(values: readonly string[]): string[] {
  return [...new Set(values.filter(isTag).map(canonicalTag))].slice(0, MAX_TAGS)
}

function isTag(value: string): boolean {
  const colon = value.indexOf(':')
  if (colon < 1 || value.length > MAX_TAG_LENGTH + colon + 1 || CONTROL.test(value)) {
    return false
  }
  const group = value.slice(0, colon).toLowerCase()
  return TAG_GROUPS.has(group) && value.slice(colon + 1).trim() !== ''
}

function canonicalTag(value: string): string {
  const colon = value.indexOf(':')
  return `${value.slice(0, colon).toLowerCase()}:${value.slice(colon + 1).trim().toLowerCase()}`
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
