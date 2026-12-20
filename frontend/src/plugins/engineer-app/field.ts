import { KernelError, requestId } from '../../kernel/client'
import type { Message } from '../../kernel/types'
import { DAY_SECONDS, STAGES, type Mark, type Marks, type OrderMarks, type PushStatus, type Stage } from './engineer-day'

export interface FieldEvent {
  type: 'status' | 'position'
  engineer_id: string
  at_s: number
  order_id?: string
  status?: PushStatus
  lat?: number
  lon?: number
  carrier?: 'person'
}

export type SendStage = (orderId: string, stage: PushStatus, atS: number, requestId: string) => Promise<void>

export type AwayMarks = Record<string, Mark>

export interface MarkStore {
  marks(): Marks
  away(): AwayMarks
  subscribe(listener: () => void): () => void
  press(orderId: string, stage: Stage, atS: number): Promise<void>
  interrupt(orderId: string, atS: number): Promise<void>
}

const PUSH = 'field-http.push'
const TOKEN = /^[0-9a-f]{64}$/
const TOKEN_KEY = 'engineer-app.token.'
const MARKS_KEY = 'engineer-app.marks.'
const AWAY_KEY = 'engineer-app.away.'
const SESSION = `engineer-app-${requestId()}`
const UNAUTHORIZED = 401
const TOKEN_REASON = 'engineer-link.token.'

export function createMarkStore(key: string, send: SendStage): MarkStore {
  let marks = loadMarks(key)
  let away = loadAway(key)
  const listeners = new Set<() => void>()

  function changed() {
    for (const listener of listeners) {
      listener()
    }
  }

  function put(orderId: string, stage: Stage, mark: Mark) {
    const own: OrderMarks = { ...marks[orderId], [stage]: mark }
    marks = { ...marks, [orderId]: own }
    saveMarks(key, marks)
    changed()
  }

  function putAway(orderId: string, mark: Mark) {
    away = { ...away, [orderId]: mark }
    saveAway(key, away)
    changed()
  }

  async function press(orderId: string, stage: Stage, atS: number) {
    const known = marks[orderId]?.[stage]
    if (known !== undefined && known.state !== 'failed') {
      return
    }
    const mark: Mark = known ?? { atS, requestId: requestId(), state: 'sending' }
    if (!Number.isInteger(mark.atS) || mark.atS < 0 || mark.atS >= DAY_SECONDS) {
      return
    }

    put(orderId, stage, { ...mark, state: 'sending' })
    try {
      await send(orderId, stage, mark.atS, mark.requestId)
    } catch (error) {
      put(orderId, stage, { ...mark, state: 'failed', reason: error instanceof KernelError ? (error.reasons[0] ?? null) : null })
      return
    }

    put(orderId, stage, { ...mark, state: 'sent' })
  }

  async function interrupt(orderId: string, atS: number) {
    const known = away[orderId]
    if (known !== undefined && known.state !== 'failed') {
      return
    }
    const mark: Mark = known ?? { atS, requestId: requestId(), state: 'sending' }

    putAway(orderId, { ...mark, state: 'sending' })
    try {
      await send(orderId, 'interrupted', mark.atS, mark.requestId)
    } catch (error) {
      putAway(orderId, { ...mark, state: 'failed', reason: error instanceof KernelError ? (error.reasons[0] ?? null) : null })
      return
    }

    putAway(orderId, { ...mark, state: 'sent' })
  }

  return {
    marks: () => marks,
    away: () => away,
    subscribe(listener) {
      listeners.add(listener)
      return () => {
        listeners.delete(listener)
      }
    },
    press,
    interrupt,
  }
}

export function statusEvent(engineerId: string, orderId: string, stage: PushStatus, atS: number): FieldEvent {
  return { type: 'status', engineer_id: engineerId, order_id: orderId, status: stage, at_s: atS }
}

export function positionEvent(engineerId: string, atS: number, coords: { latitude: number; longitude: number }): FieldEvent {
  return { type: 'position', engineer_id: engineerId, at_s: atS, lat: coords.latitude, lon: coords.longitude, carrier: 'person' }
}

export async function queryField<T>(name: string, args: Record<string, unknown>, token: string): Promise<T> {
  let response: Response
  try {
    response = await fetch(`/api/queries/${encodeURIComponent(name)}`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', Authorization: `Bearer ${token}`, 'X-Session': SESSION },
      body: JSON.stringify(args),
    })
  } catch {
    throw new KernelError(0)
  }
  if (!response.ok) {
    throw new KernelError(response.status, { reasons: await reasonsOf(response) })
  }

  return response.json() as Promise<T>
}

export async function pushFieldEvents(dayId: string, events: FieldEvent[], sentId: string, token: string | null): Promise<void> {
  const headers: Record<string, string> = { 'Content-Type': 'application/json', 'X-Session': SESSION }
  if (token !== null) {
    headers.Authorization = `Bearer ${token}`
  }
  const body = JSON.stringify({ name: PUSH, day_id: dayId, args: { events }, request_id: sentId })

  let response: Response
  try {
    response = await fetch('/api/commands', { method: 'POST', headers, body })
  } catch {
    throw new KernelError(0, { requestId: sentId })
  }

  if (!response.ok) {
    throw new KernelError(response.status, { reasons: await reasonsOf(response), requestId: sentId })
  }
}

export function isTokenRejected(error: unknown): boolean {
  if (!(error instanceof KernelError)) {
    return false
  }

  return error.status === UNAUTHORIZED || error.reasons.some((reason) => reason.key.startsWith(TOKEN_REASON))
}

export function forgetToken(engineerId: string): void {
  try {
    localStorage.removeItem(TOKEN_KEY + engineerId)
  } catch {
    return
  }
}

async function reasonsOf(response: Response): Promise<Message[]> {
  let detail: unknown
  try {
    detail = ((await response.json()) as { detail?: unknown }).detail
  } catch {
    return []
  }
  if (isMessage(detail)) {
    return [detail]
  }
  const reasons = isRecord(detail) && Array.isArray(detail.reasons) ? detail.reasons : []

  return reasons.filter(isMessage)
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isMessage(value: unknown): value is Message {
  return isRecord(value) && typeof value.key === 'string' && isRecord(value.params)
}

export function sendPosition(dayId: string, engineerId: string, atS: number, token: string | null): void {
  if (typeof navigator === 'undefined' || navigator.geolocation === undefined) {
    return
  }

  navigator.geolocation.getCurrentPosition(
    (position) => {
      void pushFieldEvents(dayId, [positionEvent(engineerId, atS, position.coords)], requestId(), token).catch(() => undefined)
    },
    () => undefined,
    { maximumAge: 60_000, timeout: 10_000 },
  )
}

export function takeToken(engineerId: string): string | null {
  const fromLink = new URLSearchParams(window.location.hash.slice(1)).get('token')
  if (fromLink !== null) {
    const { pathname, search } = window.location
    window.history.replaceState(window.history.state, '', pathname + search)
  }
  if (fromLink !== null) {
    forgetToken(engineerId)
    if (!TOKEN.test(fromLink)) {
      return null
    }
    store(TOKEN_KEY + engineerId, fromLink)
    return fromLink
  }

  const stored = read(TOKEN_KEY + engineerId)
  return stored !== null && TOKEN.test(stored) ? stored : null
}

function loadMarks(key: string): Marks {
  const text = read(MARKS_KEY + key)
  if (text === null) {
    return {}
  }

  let parsed: unknown
  try {
    parsed = JSON.parse(text)
  } catch {
    return {}
  }
  if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) {
    return {}
  }

  return unsent(parsed as Marks)
}

function unsent(marks: Marks): Marks {
  const loaded: Marks = {}
  for (const [orderId, own] of Object.entries(marks)) {
    const restored: OrderMarks = {}
    for (const [stage, mark] of Object.entries(own ?? {})) {
      if (!isStage(stage) || mark === undefined || !Number.isInteger(mark.atS) || mark.atS < 0 || mark.atS >= DAY_SECONDS || typeof mark.requestId !== 'string') {
        continue
      }
      restored[stage] = { atS: mark.atS, requestId: mark.requestId, state: mark.state === 'sent' ? 'sent' : 'failed' }
    }
    loaded[orderId] = restored
  }

  return loaded
}

function loadAway(key: string): AwayMarks {
  const text = read(AWAY_KEY + key)
  if (text === null) {
    return {}
  }

  let parsed: unknown
  try {
    parsed = JSON.parse(text)
  } catch {
    return {}
  }
  if (!isRecord(parsed)) {
    return {}
  }

  const loaded: AwayMarks = {}
  for (const [orderId, mark] of Object.entries(parsed)) {
    if (!isRecord(mark) || typeof mark.atS !== 'number' || typeof mark.requestId !== 'string') {
      continue
    }
    loaded[orderId] = { atS: mark.atS, requestId: mark.requestId, state: mark.state === 'sent' ? 'sent' : 'failed' }
  }

  return loaded
}

function saveAway(key: string, marks: AwayMarks) {
  store(AWAY_KEY + key, JSON.stringify(marks))
}

function isStage(value: string): value is Stage {
  return (STAGES as readonly string[]).includes(value)
}

function saveMarks(key: string, marks: Marks) {
  store(MARKS_KEY + key, JSON.stringify(marks))
}

function read(key: string): string | null {
  try {
    return localStorage.getItem(key)
  } catch {
    return null
  }
}

function store(key: string, value: string) {
  try {
    localStorage.setItem(key, value)
  } catch {
    return
  }
}
