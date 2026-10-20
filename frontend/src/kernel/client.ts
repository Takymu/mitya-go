import { tr } from '../i18n/i18n'
import type {
  CommandCall,
  Committed,
  Conflict,
  Dictionaries,
  Message,
  Notification,
  Operation,
  PluginStatus,
  Rejected,
  Violation,
} from './types'

const BASE = '/api'
const SESSION_KEY = 'kernel-session'
const MEGABYTE = 1024 * 1024
const MAX_BODY_BYTES = MEGABYTE

interface KernelErrorDetails {
  reasons?: Message[]
  violations?: Violation[]
  conflict?: Conflict | null
  requestId?: string | null
}

export function errorText(reason: Message | null, status = 500): string {
  const fallback = status === 0 || status === 502 || status === 503 || status === 504 ? 'ui.data.unreachable' : 'ui.data.failed'
  if (reason === null) {
    return tr(fallback)
  }
  const text = tr(reason)
  return text === reason.key ? tr(fallback) : text
}

export class KernelError extends Error {
  readonly reasons: Message[]
  readonly violations: Violation[]
  readonly conflict: Conflict | null
  readonly requestId: string | null

  constructor(
    readonly status: number,
    details: KernelErrorDetails = {},
  ) {
    super(errorText(details.reasons?.[0] ?? null, status))
    this.reasons = details.reasons ?? []
    this.violations = details.violations ?? []
    this.conflict = details.conflict ?? null
    this.requestId = details.requestId ?? null
  }
}

export type CommandInput = Omit<CommandCall, 'request_id'>

export function plugins(planId?: string | null): Promise<PluginStatus[]> {
  return send('GET', `/plugins${searchOf({ plan_id: planId })}`)
}

export function dictionaries(lang: string, planId?: string | null): Promise<Dictionaries> {
  return send('GET', `/i18n/${encodeURIComponent(lang)}${searchOf({ plan_id: planId })}`)
}

export function command(call: CommandInput, retryOf: string = requestId()): Promise<Committed> {
  return send('POST', '/commands', { ...call, request_id: retryOf }, retryOf)
}

export function query<T = unknown>(name: string, args: Record<string, unknown>): Promise<T> {
  return send('POST', `/queries/${encodeURIComponent(name)}`, args)
}

export function startOperation(
  name: string,
  call: Omit<CommandInput, 'name'>,
  retryOf: string = requestId(),
): Promise<Operation> {
  return send('POST', `/operations/${encodeURIComponent(name)}`, { ...call, name, request_id: retryOf }, retryOf)
}

export function operation(id: string): Promise<Operation> {
  return send('GET', `/operations/${encodeURIComponent(id)}`)
}

export function cancelOperation(id: string, variantIndex?: number): Promise<Operation> {
  return send('POST', `/operations/${encodeURIComponent(id)}/cancel${variantIndex === undefined ? '' : `?variant_index=${variantIndex}`}`)
}

export async function importFile(key: string, file: File, signal: AbortSignal): Promise<Operation> {
  const body = new FormData()
  body.append('files', file)
  let response: Response
  try {
    response = await fetch(`${BASE}/imports/${encodeURIComponent(key)}`, {
      method: 'POST',
      headers: { 'X-Session': sessionId() },
      body,
      signal,
    })
  } catch (error) {
    if (signal.aborted) {
      throw error
    }
    throw new KernelError(0)
  }
  if (!response.ok) {
    throw failure(response.status, await detailOf(response), null)
  }
  try {
    return (await response.json()) as Operation
  } catch {
    throw new KernelError(response.status)
  }
}

export async function exportPlanReport(dayId: string, planId: string, lang: string): Promise<string> {
  const report = await send('GET', `/exports/export.json${searchOf({ day_id: dayId, plan_id: planId, lang })}`)
  return JSON.stringify(report, null, 2)
}

export function notifications(since = ''): Promise<Notification[]> {
  return send('GET', `/notifications${searchOf({ since })}`)
}

export function requestId(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16))
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, '0')).join('')
}

function searchOf(params: Record<string, string | null | undefined>): string {
  const search = new URLSearchParams()
  for (const [key, value] of Object.entries(params)) {
    if (value) {
      search.set(key, value)
    }
  }

  const text = search.toString()
  return text === '' ? '' : `?${text}`
}

async function send<T>(method: string, path: string, body?: unknown, sentId: string | null = null): Promise<T> {
  const headers: Record<string, string> = { 'X-Session': sessionId() }
  const text = body === undefined ? undefined : JSON.stringify(body)
  if (text !== undefined) {
    headers['Content-Type'] = 'application/json'
  }
  if (text !== undefined && new TextEncoder().encode(text).length > MAX_BODY_BYTES) {
    const reason = { key: 'kernel.body.too-large', params: { max_mb: MAX_BODY_BYTES / MEGABYTE } }
    throw new KernelError(413, { reasons: [reason], requestId: sentId })
  }

  let response: Response
  try {
    response = await fetch(BASE + path, { method, headers, body: text })
  } catch {
    throw new KernelError(0, { requestId: sentId })
  }
  if (!response.ok) {
    throw failure(response.status, await detailOf(response), sentId)
  }

  try {
    return (await response.json()) as T
  } catch {
    throw new KernelError(response.status, { requestId: sentId })
  }
}

let memorySession: string | null = null

function sessionId(): string {
  try {
    const stored = localStorage.getItem(SESSION_KEY) ?? sessionStorage.getItem(SESSION_KEY)
    if (stored) {
      localStorage.setItem(SESSION_KEY, stored)
      return stored
    }
    const created = requestId()
    localStorage.setItem(SESSION_KEY, created)
    sessionStorage.setItem(SESSION_KEY, created)
    return created
  } catch {
    try {
      const stored = sessionStorage.getItem(SESSION_KEY)
      if (stored) {
        return stored
      }
      const created = requestId()
      sessionStorage.setItem(SESSION_KEY, created)
      return created
    } catch {
      memorySession ??= requestId()
      return memorySession
    }
  }
}

async function detailOf(response: Response): Promise<unknown> {
  try {
    const body: unknown = await response.json()
    return isRecord(body) ? body.detail : null
  } catch {
    return null
  }
}

function failure(status: number, detail: unknown, requestId: string | null): KernelError {
  if (isConflict(detail)) {
    return new KernelError(status, { reasons: [detail.reason], conflict: detail, requestId })
  }
  if (isRejected(detail)) {
    return new KernelError(status, { reasons: detail.reasons, violations: detail.violations, requestId })
  }
  if (isMessage(detail)) {
    return new KernelError(status, { reasons: [detail], requestId })
  }
  return new KernelError(status, { requestId })
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}

function isMessage(value: unknown): value is Message {
  return isRecord(value) && typeof value.key === 'string' && isRecord(value.params)
}

function isConflict(value: unknown): value is Conflict {
  return isRecord(value) && typeof value.plan_id === 'string' && isMessage(value.reason)
}

function isRejected(value: unknown): value is Rejected {
  return (
    isRecord(value) &&
    Array.isArray(value.reasons) &&
    value.reasons.every(isMessage) &&
    Array.isArray(value.violations)
  )
}
