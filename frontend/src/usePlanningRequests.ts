import { useCallback, useRef, useState } from 'react'

import { api, ApiError, streamJob, type PlanRequest } from './api'
import { tr } from './i18n/i18n'
import { VARIANT_ORDER } from './labels'
import type { JobProgress, Objective, Plan, PlanEvent, PlanResponse, ReplanResponse, RunningJob } from './types'

const BALANCE_PHASE_S = 6
const RESUME_AUTO_VARIANTS = ['min_engineers', 'min_distance']

export function balancePhaseS(objective: Objective): number {
  return objective === 'auto' || objective === 'balanced' ? BALANCE_PHASE_S : 0
}

export function expectedVariants(objective: Objective, resume: boolean): string[] {
  if (objective !== 'auto') {
    return [objective]
  }

  return resume ? RESUME_AUTO_VARIANTS : VARIANT_ORDER
}

function parseReplan(data: unknown): ReplanResponse {
  const body = data as Partial<ReplanResponse>
  if (!body.plan || !body.diff || !body.scenario) {
    throw new ApiError('Сервис прислал неполный итог перепланирования.', 0)
  }
  return body as ReplanResponse
}

export function usePlanningRequests() {
  const [job, setJob] = useState<RunningJob | null>(null)
  const abortRef = useRef<AbortController | null>(null)
  const jobIdRef = useRef<string | null>(null)

  const onProgress = useCallback((progress: JobProgress) => {
    setJob((current) =>
      current
        ? {
            ...current,
            last: progress,
            byVariant: { ...current.byVariant, [progress.variant || 'plan']: progress },
          }
        : current,
    )
  }, [])

  const cancelPlan = useCallback(() => {
    abortRef.current?.abort()
    const jobId = jobIdRef.current
    jobIdRef.current = null
    if (jobId) {
      api.cancelJob(jobId).catch(() => undefined)
    }
  }, [])

  const requestPlan = useCallback(async (request: PlanRequest): Promise<PlanResponse | null> => {
    cancelPlan()
    const controller = new AbortController()
    abortRef.current = controller
    setJob({
      kind: 'plan',
      label: tr('ui.shell.run.plan'),
      startedAt: Date.now(),
      budgetS: request.timeLimit + balancePhaseS(request.objective),
      last: null,
      byVariant: {},
      expected: expectedVariants(request.objective, Boolean(request.resumePlanId)),
    })
    try {
      const { job_id } = await api.planJob(request, controller.signal)
      jobIdRef.current = job_id
      const response = await streamJob<PlanResponse>(job_id, { onProgress, signal: controller.signal })
      return abortRef.current === controller ? response : null
    } finally {
      if (abortRef.current === controller) {
        jobIdRef.current = null
        setJob(null)
      }
    }
  }, [onProgress, cancelPlan])

  const requestEvent = useCallback(async (before: Plan, event: PlanEvent): Promise<ReplanResponse> => {
    setJob({
      kind: 'event',
      label: tr('ui.shell.run.event'),
      startedAt: Date.now(),
      budgetS: before.params.time_limit_s,
      last: null,
      byVariant: {},
      expected: [],
    })
    try {
      const { job_id } = await api.eventJob(before.id, event)
      return await streamJob<ReplanResponse>(job_id, { onProgress, parse: parseReplan })
    } finally {
      setJob(null)
    }
  }, [onProgress])

  return { job, cancelPlan, requestPlan, requestEvent }
}
