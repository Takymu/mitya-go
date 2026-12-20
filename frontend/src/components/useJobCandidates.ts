import { useEffect, useMemo, useState } from 'react'

import { api } from '../api'
import { routeSequenceKey } from '../derive'
import { tr } from '../i18n/i18n'
import { query } from '../kernel/client'
import type { Message } from '../kernel/types'
import { hhmm, minutes } from '../time'
import type { Candidate, CandidateRating, CandidateReasonCode, Plan, ShiftedVisit } from '../types'
import type { CandidatePreview } from './MapView'

export type AssignResult = { ok: boolean; text: string }

export function canTake(rows: Candidate[], engineerId: string): boolean {
  return rows.find((r) => r.engineer_id === engineerId)?.feasible ?? false
}

export function takeReason(rows: Candidate[], engineerId: string): string | null {
  return rows.find((r) => r.engineer_id === engineerId)?.reason ?? null
}

export function blockedReasons(rows: Candidate[]): { code: CandidateReasonCode | null; count: number }[] {
  const counts = new Map<CandidateReasonCode | null, number>()
  for (const row of rows) {
    counts.set(row.reason_code, (counts.get(row.reason_code) ?? 0) + 1)
  }
  return [...counts].map(([code, count]) => ({ code, count })).sort((a, b) => b.count - a.count)
}

export function byScore<T>(items: T[], scoreOf: (item: T) => number | null | undefined): T[] {
  const score = (item: T) => scoreOf(item) ?? -Infinity
  return [...items].sort((a, b) => score(b) - score(a))
}

type CandidateRows = { state: 'loading' } | Loaded

type Loaded = { state: 'ready'; rows: Candidate[] } | { state: 'error'; text: string }

interface KernelShift {
  order_id: string
  from_start: number
  to_start: number
}

export interface KernelCandidate {
  engineer_id: string
  feasible: boolean
  reason: Message | null
  cause: Message | null
  position: number | null
  arrive: number | null
  start: number | null
  added_m: number | null
  added_min?: number | null
  donor_removed_m: number
  total_delta_m: number | null
  shifted: KernelShift[]
  preview: Record<string, string[]>
  rating: CandidateRating | null
}

const REASON_CODES: Record<string, CandidateReasonCode> = {
  'reachability.locked': 'LOCKED',
  'reachability.unavailable': 'ENGINEER_UNAVAILABLE',
  'reachability.pushes': 'CAPACITY',
  'reachability.no-room': 'CAPACITY',
}

export function candidateFromKernel(row: KernelCandidate): Candidate {
  return {
    engineer_id: row.engineer_id,
    feasible: row.feasible,
    reason_code: row.reason ? (REASON_CODES[row.reason.key] ?? null) : null,
    reason: row.reason ? tr(row.reason) : null,
    position: row.position,
    arrival: row.arrive === null ? null : hhmm(row.arrive),
    start: row.start === null ? null : hhmm(row.start),
    added_km: row.added_m === null ? null : row.added_m / 1000,
    added_min: row.added_min ?? null,
    donor_removed_km: row.donor_removed_m / 1000,
    total_delta_km: row.total_delta_m === null ? null : row.total_delta_m / 1000,
    shifted: row.shifted.map((visit): ShiftedVisit => ({ order_id: visit.order_id, from_start: hhmm(visit.from_start), to_start: hhmm(visit.to_start) })),
    preview_routes: row.preview,
    rating: row.rating,
  }
}

const pending = new Map<string, Promise<Loaded>>()

export function fetchCandidates(planId: string, orderId: string, atTime?: string | null): Promise<Loaded> {
  const key = [planId, orderId, atTime ?? ''].join('|')
  const known = pending.get(key)
  if (known) {
    return known
  }
  const loading = loadCandidates(planId, orderId, atTime).finally(() => pending.delete(key))
  pending.set(key, loading)
  return loading
}

async function loadCandidates(planId: string, orderId: string, atTime?: string | null): Promise<Loaded> {
  try {
    const args = { plan_id: planId, order_id: orderId, ...(atTime ? { at: minutes(atTime) } : {}) }
    const rows = await query<KernelCandidate[]>('reachability.candidates', args)
    if (Array.isArray(rows)) {
      return { state: 'ready', rows: rows.map(candidateFromKernel) }
    }
  } catch {
    return legacyCandidates(planId, orderId, atTime)
  }
  return legacyCandidates(planId, orderId, atTime)
}

async function legacyCandidates(planId: string, orderId: string, atTime?: string | null): Promise<Loaded> {
  try {
    return { state: 'ready', rows: await api.candidates(planId, orderId, undefined, atTime) }
  } catch (error) {
    return { state: 'error', text: (error as Error).message }
  }
}

interface Options {
  atTime?: string | null
  plan: Plan
  orderId: string
  enabled: boolean
  locked: boolean
  assignedEngineerId: string | undefined
  onPreview: (preview: CandidatePreview | null) => void
  onAssign: (orderId: string, engineerId: string | null, position: number | 'best') => Promise<AssignResult>
}

export function useJobCandidates({ plan, orderId, enabled, locked, assignedEngineerId, onPreview, onAssign, atTime }: Options) {
  const [rows, setRows] = useState<CandidateRows>({ state: 'loading' })
  const [hover, setHover] = useState<string | null>(null)
  const [picked, setPicked] = useState<string | null>(null)
  const [pending, setPending] = useState<string | null>(null)
  const [result, setResult] = useState<AssignResult | null>(null)
  const [rowError, setRowError] = useState<{ id: string; text: string } | null>(null)
  const key = routeSequenceKey(plan)

  useEffect(() => {
    setHover(null)
    setPicked(null)
    setRowError(null)
  }, [orderId, key, plan.version])
  useEffect(() => setResult(null), [orderId])

  useEffect(() => {
    if (!enabled || locked) {
      return
    }
    const controller = new AbortController()
    setRows({ state: 'loading' })
    void fetchCandidates(plan.id, orderId, atTime).then((loaded) => {
      if (controller.signal.aborted) {
        return
      }
      if (loaded.state !== 'ready') {
        setRows(loaded)
        return
      }
      const rows = loaded.rows.filter((row) => row.engineer_id !== assignedEngineerId)
      setRows({ state: 'ready', rows: plan.params?.objective === 'rating_priority' ? byScore(rows, (row) => row.rating?.score) : rows })
    })
    return () => controller.abort()
  }, [enabled, locked, plan.id, plan.version, orderId, assignedEngineerId, key, atTime])

  const list = rows.state === 'ready' ? rows.rows : []
  const active = list.find((row) => row.engineer_id === (hover ?? picked)) ?? null

  useEffect(() => {
    if (active && active.feasible && Object.keys(active.preview_routes).length) {
      onPreview({ orderId, engineerId: active.engineer_id, routes: active.preview_routes })
    } else {
      onPreview(null)
    }
  }, [active, onPreview, orderId, key])
  useEffect(() => () => onPreview(null), [onPreview])

  const feasible = useMemo(() => list.filter((row) => row.feasible), [list])
  const blocked = useMemo(() => list.filter((row) => !row.feasible), [list])

  async function assign(row: Candidate | null) {
    const engineerId = row ? row.engineer_id : null
    setPending(engineerId ?? '__none__')
    setRowError(null)
    const outcome = await onAssign(orderId, engineerId, row && row.position !== null ? row.position : 'best')
    setPending(null)
    if (outcome.ok) {
      setResult(outcome)
      setPicked(null)
      setHover(null)
    } else if (engineerId) {
      setRowError({ id: engineerId, text: outcome.text })
    } else {
      setResult(outcome)
    }
    return outcome
  }

  return { rows, setHover, picked, setPicked, pending, result, rowError, list, active, feasible, blocked, assign }
}
