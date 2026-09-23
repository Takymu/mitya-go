import type { DomainManifest } from './domain'
import type {
  Objective,
  JobExplanation,
  PlanEvent,
  PlanGeometry,
  PlanResponse,
  ReplanResponse,
  Scenario,
  ScenarioBrief,
} from './types'

const BASE = '/api'

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(BASE + path, {
    headers: { 'Content-Type': 'application/json' },
    ...init,
  })
  if (!response.ok) {
    let message = `Ошибка ${response.status}`
    try {
      const body = await response.json()
      if (typeof body.detail === 'string') message = body.detail
      else if (Array.isArray(body.detail)) message = body.detail.map((d: any) => d.msg).join('; ')
    } catch {
      /* тело не разобралось — показываем код */
    }
    throw new Error(message)
  }
  return response.json() as Promise<T>
}

export const api = {
  scenarios: () => request<ScenarioBrief[]>('/scenarios'),

  domain: (id: string) => request<DomainManifest>(`/domains/${id}`),

  scenario: (id: string) => request<Scenario>(`/scenarios/${id}`),

  plan: (
    scenarioId: string,
    objective: Objective,
    timeLimit: number,
    breaks: boolean,
    workerCount: number | null,
    allowReschedule: boolean,
  ) =>
    request<PlanResponse>('/plans', {
      method: 'POST',
      body: JSON.stringify({
        scenario_id: scenarioId,
        params: {
          objective,
          time_limit_s: timeLimit,
          breaks,
          allow_reschedule: allowReschedule,
        },
        worker_count: workerCount,
      }),
    }),

  event: (planId: string, event: PlanEvent) =>
    request<ReplanResponse>(`/plans/${planId}/events`, {
      method: 'POST',
      body: JSON.stringify(event),
    }),

  manual: (planId: string, jobId: string, workerId: string | null) =>
    request<PlanResponse>(`/plans/${planId}/manual`, {
      method: 'POST',
      body: JSON.stringify({ job_id: jobId, worker_id: workerId, position: 'best' }),
    }),

  geometry: (planId: string) => request<PlanGeometry>(`/plans/${planId}/geometry`),

  explain: (planId: string, jobId: string) =>
    request<JobExplanation & { assigned: boolean; reason?: string; reason_code?: string; title?: string }>(
      `/plans/${planId}/explain/${jobId}`,
    ),

  exportUrl: (planId: string) => `${BASE}/plans/${planId}/export`,
}
