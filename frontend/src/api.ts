import { tr } from './i18n/i18n'
import { requestId } from './kernel/client'
import { humanizeCodes } from './labels'
import type {
  Candidate,
  JobProgress,
  Metrics,
  NearestWindow,
  Objective,
  ObjectFactors,
  PlanEvent,
  PlanGeometry,
  PlanResponse,
  SavedPlan,
  Scenario,
  ScenarioBrief,
  WorkType,
} from './types'

const BASE = '/api'

export const operationId = requestId

export interface LegScope {
  planId?: string | null
  scenarioId?: string | null
  engineerCount?: number | null
}

export interface RoadLegs {
  available: boolean
  legs: Record<string, ([number, number][] | null)[]>
}

export class ApiError extends Error {
  constructor(
    message: string,
    readonly status: number,
  ) {
    super(message)
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  let response: Response
  try {
    response = await fetch(BASE + path, {
      headers: init?.body instanceof FormData ? undefined : { 'Content-Type': 'application/json' },
      ...init,
    })
  } catch (e) {
    if ((e as Error).name === 'AbortError') {
      throw e
    }
    throw new ApiError(tr('ui.labels.error.no-answer'), 0)
  }
  if (!response.ok) {
    let message = tr('ui.labels.error.status', { status: response.status })
    try {
      const body = await response.json()
      if (typeof body.detail === 'string') {
        message = body.detail
      } else if (Array.isArray(body.detail)) {
        message = body.detail.map((d: any) => d.msg).join('; ')
      }
    } catch {}
    throw new ApiError(humanizeCodes(message), response.status)
  }
  return response.json() as Promise<T>
}

export interface PlanRequest {
  scenarioId: string
  objective: Objective
  timeLimit: number
  lunch: boolean
  engineerCount: number | null
  allowReschedule: boolean
  requiredOrders: string[]
  variableDuration?: boolean
  startMode?: 'existing' | 'mixed' | 'office' | 'home'
  resumePlanId?: string
  atTime?: string | null
  variant?: PlanVariant
}

export interface PlanVariant {
  plugins: string[]
  settings: Record<string, Record<string, unknown>>
}

const legacyStartMode = (mode = 'existing') => (mode === 'mixed' ? 'existing' : mode)

const planRequestBody = (r: PlanRequest) =>
  JSON.stringify({
    scenario_id: r.scenarioId,
    params: {
      objective: r.objective,
      time_limit_s: r.timeLimit,
      lunch: r.lunch,
      allow_reschedule: r.allowReschedule,
      required_orders: r.requiredOrders,
      variable_duration: r.variableDuration ?? false,
      start_mode: legacyStartMode(r.startMode),
      workforce_mode: r.objective === 'rating_priority' ? 'expandable' : 'fixed',
      no_improve_s: Math.max(6, Math.floor(r.timeLimit / 3)),
    },
    engineer_count: r.engineerCount,
    resume_plan_id: r.resumePlanId,
    at_time: r.atTime,
    ...(r.variant ? { variant: r.variant } : {}),
  })

export interface JobHandlers<T, P = JobProgress> {
  onProgress: (progress: P) => void
  signal?: AbortSignal
  parse?: (data: unknown) => T
}

export function streamJob<T, P = JobProgress>(jobId: string, handlers: JobHandlers<T, P>): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const source = new EventSource(`${BASE}/plans/jobs/${encodeURIComponent(jobId)}/events`)
    let settled = false
    const settleAndClose = (fn: () => void) => {
      if (settled) {
        return
      }
      settled = true
      source.close()
      fn()
    }
    handlers.signal?.addEventListener('abort', () =>
      settleAndClose(() => reject(new DOMException('aborted', 'AbortError'))),
    )
    source.addEventListener('progress', (e) => {
      let progress: P
      try {
        progress = JSON.parse(e.data)
      } catch {
        return
      }
      handlers.onProgress(progress)
    })
    source.addEventListener('cancelled', () => settleAndClose(() => reject(new DOMException('cancelled', 'AbortError'))))
    source.addEventListener('done', (e) => {
      settleAndClose(() => {
        try {
          const data = JSON.parse(e.data)
          resolve(handlers.parse ? handlers.parse(data) : (data as T))
        } catch (err) {
          reject(new ApiError(tr('ui.labels.error.partial-result'), 0))
        }
      })
    })
    source.addEventListener('error', (e) => {
      if (e instanceof MessageEvent) {
        let message = String(e.data)
        try {
          message = JSON.parse(e.data).detail
        } catch {}
        settleAndClose(() => reject(new ApiError(humanizeCodes(message), 0)))
        return
      }
      if (source.readyState === EventSource.CLOSED) {
        settleAndClose(() => reject(new ApiError(tr('ui.labels.error.stream-lost'), 0)))
      }
    })
  })
}

export const api = {
  rating: (planId: string, engineerId: string) => request<any>(`/plans/${planId}/engineers/${engineerId}/rating`),
  completion: (planId: string, orderId: string) => request<any>(`/plans/${planId}/orders/${orderId}/completion`),
  complete: (planId: string, orderId: string, atTime: string) => request<any>(`/plans/${planId}/orders/${orderId}/complete`, { method: 'POST', body: JSON.stringify({ at_time: atTime }) }),
  feedback: (completionId: string, stars: number, comment: string) => request<any>(`/completions/${completionId}/feedback`, { method: 'PUT', body: JSON.stringify({ stars, comment }) }),
  withdrawFeedback: (completionId: string) => request<{ feedback: null }>(`/completions/${completionId}/feedback`, { method: 'DELETE' }),
  factors: (planId: string, orderId: string, factors: ObjectFactors, atTime: string | null) => request<PlanResponse>(`/plans/${planId}/orders/${orderId}/factors`, { method: 'POST', body: JSON.stringify({ factors, at_time: atTime }) }),
  start: (planId: string, engineerId: string, mode: string, atTime: string | null) => request<PlanResponse>(`/plans/${planId}/engineers/${engineerId}/start`, { method: 'POST', body: JSON.stringify({ mode, at_time: atTime }) }),
  recovery: (planId: string, orderId: string, action: 'today' | 'tomorrow', atTime: string | null) => request<PlanResponse>(`/plans/${planId}/orders/${orderId}/recovery`, { method: 'POST', body: JSON.stringify({ action, agreed: true, operation_id: operationId(), at_time: atTime }) }),
  scenarios: () => request<ScenarioBrief[]>('/scenarios'),

  scenario: (id: string, variableDuration = false, startMode = 'existing') => request<Scenario>(`/scenarios/${id}?variable_duration=${variableDuration}&start_mode=${legacyStartMode(startMode)}`),
  scenarioBaseline: (id: string, engineerCount: number | null, signal?: AbortSignal, variableDuration = false, startMode = 'existing') =>
    request<Metrics>(`/scenarios/${id}/baseline?variable_duration=${variableDuration}&start_mode=${legacyStartMode(startMode)}${engineerCount ? `&engineer_count=${engineerCount}` : ''}`, { signal }),

  workTypes: () => request<{ work_types: WorkType[] }>('/reference').then((r) => r.work_types),

  upload: (file: File) => {
    const form = new FormData()
    form.append('synthetic', file)
    return request<Scenario>('/scenarios/upload', { method: 'POST', body: form })
  },

  uploadJob: (file: File, signal?: AbortSignal) => {
    const form = new FormData()
    form.append('synthetic', file)
    return request<{ job_id: string }>('/scenarios/upload/jobs', { method: 'POST', body: form, signal })
  },

  planJob: (r: PlanRequest, signal?: AbortSignal) =>
    request<{ job_id: string }>('/plans/jobs', { method: 'POST', signal, body: planRequestBody(r) }),
  cancelJob: (jobId: string) => request<{ status: string }>(`/plans/jobs/${encodeURIComponent(jobId)}/cancel`, { method: 'POST' }),

  getPlan: (planId: string) => request<PlanResponse>(`/plans/${planId}`),
  materializeBaseline: (planId: string) => request<PlanResponse>(`/plans/${planId}/baseline`, { method: 'POST' }),
  currentPlan: (scenarioId: string) => request<PlanResponse | null>(`/plans/current?scenario_id=${encodeURIComponent(scenarioId)}`),

  select: (planId: string, options?: { from_plan_id?: string; undo?: boolean; operation_id?: string; at_time?: string | null; reset_execution?: boolean }) =>
    request<PlanResponse>(`/plans/${planId}/select`, { method: 'POST', body: options ? JSON.stringify(options) : undefined }),

  eventJob: (planId: string, event: PlanEvent) =>
    request<{ job_id: string }>(`/plans/${planId}/events/jobs`, {
      method: 'POST',
      body: JSON.stringify(event),
    }),

  manual: (planId: string, orderId: string, engineerId: string | null, position: number | 'best' = 'best', atTime?: string | null) =>
    request<PlanResponse>(`/plans/${planId}/manual`, {
      method: 'POST',
      body: JSON.stringify({ order_id: orderId, engineer_id: engineerId, position, expected_plan_id: planId, operation_id: operationId(), at_time: atTime }),
    }),

  candidates: (planId: string, orderId: string, signal?: AbortSignal, atTime?: string | null) =>
    request<Candidate[]>(`/plans/${planId}/candidates/${encodeURIComponent(orderId)}${atTime ? `?at_time=${atTime}` : ''}`, { signal }),

  nearest: (planId: string, orderId: string, signal?: AbortSignal, atTime?: string | null) =>
    request<NearestWindow>(`/plans/${planId}/nearest/${encodeURIComponent(orderId)}${atTime ? `?at_time=${atTime}` : ''}`, { signal }),

  geometry: (planId: string, engineerIds?: string[]) => {
    const params = new URLSearchParams(engineerIds?.map((id) => ['engineer_ids', id]))
    return request<PlanGeometry>(`/plans/${planId}/geometry${params.size ? `?${params}` : ''}`)
  },

  geometryLegs: (body: LegScope & { routes: Record<string, string[]> }) =>
    request<RoadLegs>('/geometry/legs', {
      method: 'POST',
      body: JSON.stringify({
        plan_id: body.planId ?? null,
        scenario_id: body.scenarioId ?? null,
        engineer_count: body.engineerCount ?? null,
        routes: body.routes,
      }),
    }),

  savePlan: (planId: string, name: string) =>
    request<SavedPlan>('/saved', { method: 'POST', body: JSON.stringify({ plan_id: planId, name }) }),

  savedPlans: (scenarioId: string) => request<SavedPlan[]>(`/saved?scenario_id=${encodeURIComponent(scenarioId)}`),

  loadSaved: (savedId: string, ontoPlanId?: string) =>
    request<PlanResponse>(`/saved/${savedId}/load${ontoPlanId ? `?onto=${encodeURIComponent(ontoPlanId)}` : ''}`, { method: 'POST' }),

  renamePlan: (planId: string, name: string) => request<PlanResponse>(`/plans/${planId}`, { method: 'PATCH', body: JSON.stringify({ name }) }),

  deletePlan: (planId: string) => request<{ deleted: string }>(`/plans/${planId}`, { method: 'DELETE' }),

  previewSaved: (savedId: string) => request<PlanResponse>(`/saved/${savedId}/preview`, { method: 'POST' }),

  copySaved: (savedId: string, name: string) => request<SavedPlan>(`/saved/${savedId}/copy`, { method: 'POST', body: JSON.stringify({ name }) }),

  savedExportUrl: (savedId: string) => `${BASE}/saved/${savedId}/export`,

  renameSaved: (savedId: string, name: string) => request<SavedPlan>(`/saved/${savedId}`, { method: 'PATCH', body: JSON.stringify({ name }) }),

  deleteSaved: (savedId: string) => request<{ deleted: string }>(`/saved/${savedId}`, { method: 'DELETE' }),

  exportUrl: (planId: string) => `${BASE}/plans/${planId}/export`,
}
