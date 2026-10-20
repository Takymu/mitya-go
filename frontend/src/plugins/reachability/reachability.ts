import type { Message } from '../../kernel/types'

export const ZONE_QUERY = 'reachability.reach'
export const ZONE_TOOL = 'reachability.zone'
export const MAX_VERTICES = 5000
export const ASK_GAP_MS = 250

export interface ZoneArgs {
  day_id: string | null
  plan_id: string | null
  at: number | null
  engineer_id: string
}

export interface ReachedOrder {
  order_id: string
  minutes: number
}

export interface Zone {
  engineer_id: string
  title: Message | null
  polygon: [number, number][]
  orders: ReachedOrder[]
  reason: Message | null
}

export interface ZoneFeed {
  want: (args: ZoneArgs | null) => void
  stop: () => void
}

export function parseZone(raw: unknown): Zone | null {
  if (!isRecord(raw) || typeof raw.engineer_id !== 'string') {
    return null
  }
  const { isochrone, orders, title = null, reason = null } = raw
  if (!isList(isochrone, MAX_VERTICES, isVertex) || !isList(orders, MAX_VERTICES, isReached)) {
    return null
  }
  if (!isMessageOrNull(title) || !isMessageOrNull(reason)) {
    return null
  }

  return {
    engineer_id: raw.engineer_id,
    title,
    polygon: isochrone.map(([lat, lon]) => [lat, lon]),
    orders: orders.map(({ order_id, minutes }) => ({ order_id, minutes })),
    reason,
  }
}

export function zoneFeed(ask: (args: ZoneArgs) => Promise<unknown>, show: (zone: Zone | null) => void, gapMs = ASK_GAP_MS): ZoneFeed {
  let wanted: ZoneArgs | null = null
  let sentAt = Number.NEGATIVE_INFINITY
  let timer: ReturnType<typeof setTimeout> | undefined

  function send(args: ZoneArgs) {
    sentAt = Date.now()
    const answered = (zone: Zone | null) => {
      if (wanted === args) {
        show(zone)
      }
    }
    ask(args).then((raw) => answered(parseZone(raw)), () => answered(null))
  }

  return {
    want(args) {
      clearTimeout(timer)
      wanted = args
      if (args === null) {
        show(null)
        return
      }
      timer = setTimeout(() => send(args), Math.max(0, sentAt + gapMs - Date.now()))
    },
    stop() {
      clearTimeout(timer)
      wanted = null
    },
  }
}

function isList<T>(value: unknown, limit: number, isItem: (item: unknown) => item is T): value is T[] {
  return Array.isArray(value) && value.length <= limit && value.every(isItem)
}

function isVertex(value: unknown): value is [number, number] {
  if (!Array.isArray(value) || value.length !== 2) {
    return false
  }
  const [lat, lon] = value

  return isWithin(lat, 90) && isWithin(lon, 180)
}

function isWithin(value: unknown, limit: number): value is number {
  return typeof value === 'number' && Number.isFinite(value) && Math.abs(value) <= limit
}

function isReached(value: unknown): value is ReachedOrder {
  return isRecord(value) && typeof value.order_id === 'string' && typeof value.minutes === 'number' && Number.isFinite(value.minutes)
}

function isMessageOrNull(value: unknown): value is Message | null {
  return value === null || (isRecord(value) && typeof value.key === 'string' && isRecord(value.params))
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}
