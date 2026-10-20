import { useCallback, useEffect, useRef, useState } from 'react'

import type { Plan } from '../kernel/types'
import type { PlanParamsUi } from '../components/PlanControl'
import type { NamedPlanPreset, PlanPreset } from '../shell/editor-context'
import type { ComputeParams, Compute } from './useCompute'
import { useCompute } from './useCompute'

export const RECOMPUTE_MODES = ['minimal', 'balanced', 'free'] as const
export type RecomputeMode = typeof RECOMPUTE_MODES[number]

interface KernelPlanningInput {
  dayId: string
  enabled: boolean
  base: KernelParams | null
  currentPlanId: string | null
  currentPlanVersion: number | null
  onDone: (planId: string, dayId: string) => void
}

export interface KernelParams {
  plugins: string[]
  settings: Record<string, Record<string, unknown>>
}

export interface KernelPlanning {
  compute: Compute
  run: (params: PlanParamsUi, preset?: PlanPreset, continueDay?: boolean) => void
  recompute: (source: Plan, mode: RecomputeMode) => Promise<boolean>
  cancel: () => void
}

const EMPTY_ARGS = {}
const NO_IMPROVE_MIN_S = 6
const MIXED_HOME_SHARE = 0.5

export function useKernelPlanning({ dayId, enabled, base, currentPlanId, currentPlanVersion, onDone }: KernelPlanningInput): KernelPlanning {
  const [input, setInput] = useState<ComputeParams>({ day_id: dayId, args: EMPTY_ARGS })
  const planned = useRef<ComputeParams | null>(null)
  const recomputeStarted = useRef<((success: boolean) => void) | null>(null)
  const opened = useRef<string | null>(null)
  const selectedDay = useRef(dayId)
  const latest = useRef({ base, dayId, currentPlanId, currentPlanVersion, onDone, input })
  const compute = useCompute(input)
  latest.current = { base, dayId, currentPlanId, currentPlanVersion, onDone, input }

  useEffect(() => {
    if (planned.current !== null && same(latest.current.input, planned.current)) {
      planned.current = null
      const resolve = recomputeStarted.current
      recomputeStarted.current = null
      void compute.start().then((success) => resolve?.(success !== false))
    }
  }, [compute.start, input])

  useEffect(() => {
    if (selectedDay.current !== dayId) {
      selectedDay.current = dayId
      planned.current = null
      setInput({ day_id: dayId, args: EMPTY_ARGS })
    }
  }, [dayId])

  useEffect(() => {
    if (compute.state === 'running') {
      opened.current = null
      return
    }
    if (compute.state !== 'done' || compute.planId === null || opened.current === compute.planId) {
      return
    }
    opened.current = compute.planId
    onDone(compute.planId, input.day_id ?? dayId)
  }, [compute.state, compute.planId, input.day_id, dayId, onDone])

  const run = useCallback(
    (params: PlanParamsUi, preset?: PlanPreset, continueDay = false) => {
      if (!enabled) {
        return
      }
      const current = latest.current
      const planId = continueDay ? current.currentPlanId : null
      const next: ComputeParams = {
        day_id: current.dayId,
        ...(planId === null ? {} : { plan_id: planId, expected_version: current.currentPlanVersion }),
        args: kernelComputeArgs(params, preset?.variant ?? current.base, preset?.variants),
      }
      if (same(current.input, next)) {
        void compute.start()
        return
      }
      planned.current = next
      setInput(next)
    },
    [enabled, compute.start],
  )

  const recompute = (source: Plan, mode: RecomputeMode): Promise<boolean> => {
    if (!enabled || compute.state === 'running') {
      return Promise.resolve(false)
    }
    const next: ComputeParams = { day_id: source.day_id, plan_id: source.id, expected_version: source.version, args: { recompute_mode: mode } }
    if (same(latest.current.input, next)) {
      return compute.start().then((success) => success !== false)
    }
    planned.current = next
    setInput(next)
    return new Promise((resolve) => { recomputeStarted.current = resolve })
  }

  return { compute, run, recompute, cancel: () => compute.cancel() }
}

export function kernelComputeArgs(params: PlanParamsUi, base: KernelParams | null, presets?: NamedPlanPreset[]): Record<string, unknown> {
  const plugins = [...(base?.plugins ?? [])]
  const settings = copySettings(base?.settings ?? {})

  toggle(plugins, 'lunch-break', params.lunch)
  toggle(plugins, 'duration-variable', params.variableDuration)
  applyStartMode(plugins, settings, params.startMode)
  applyObjective(plugins, settings, params)

  const kernel = (settings.kernel ??= {})
  kernel.time_limit_s = params.timeLimit
  kernel.no_improve_s ??= Math.min(params.timeLimit, Math.max(NO_IMPROVE_MIN_S, Math.floor(params.timeLimit / 3)))

  if (presets !== undefined && presets.length > 0) {
    const variants = presets.map((preset) => ({
      ...kernelComputeArgs(preset.params, preset.variant ?? base),
      name: preset.name,
    }))
    return { plugins, settings, variants }
  }

  if (params.objective === 'auto') {
    const objectives = ['min_engineers', 'min_distance', 'balanced'] as const
    const variants = objectives.map((objective) => kernelComputeArgs({ ...params, objective }, base))
    return { plugins, settings, variants }
  }
  return { plugins, settings }
}

function applyStartMode(plugins: string[], settings: Record<string, Record<string, unknown>>, mode: PlanParamsUi['startMode']) {
  if (mode === 'office') {
    remove(plugins, 'start-home')
    ensure(plugins, 'start-office')
    settings['start-office'] = { ...settings['start-office'], mode: 'office' }
  }
  if (mode === 'mixed') {
    remove(plugins, 'start-home')
    const office = plugins.indexOf('start-office')
    plugins.splice(office < 0 ? plugins.length : office, 0, 'start-home')
    settings['start-home'] = { ...settings['start-home'], everyone: false, share: MIXED_HOME_SHARE }
  }
  if (mode === 'home') {
    remove(plugins, 'start-office')
    ensure(plugins, 'start-home')
    settings['start-home'] = { ...settings['start-home'], everyone: true, engineers: [] }
  }
}

function applyObjective(plugins: string[], settings: Record<string, Record<string, unknown>>, params: PlanParamsUi) {
  if (params.objective === 'rating_priority') {
    ensure(plugins, 'rating')
    settings.rating = { ...settings.rating, priority: true }
  } else if (plugins.includes('rating')) {
    settings.rating = { ...settings.rating, priority: false }
  }
  toggle(plugins, 'load-balance', params.objective === 'balanced')
  const fleet = fleetSettings(params.objective, params.engineerCount)
  if (fleet === null) {
    remove(plugins, 'fleet-size')
    return
  }
  ensure(plugins, 'fleet-size')
  settings['fleet-size'] = { ...settings['fleet-size'], ...fleet }
}

function fleetSettings(objective: PlanParamsUi['objective'], count: number | null): Record<string, unknown> | null {
  if (objective === 'min_engineers') {
    return { min_engineers: true, engineers: null }
  }
  if (count !== null) {
    return { min_engineers: false, engineers: count }
  }
  if (objective === 'auto') {
    return { min_engineers: true, engineers: null }
  }
  return null
}

function copySettings(settings: Record<string, Record<string, unknown>>): Record<string, Record<string, unknown>> {
  return Object.fromEntries(Object.entries(settings).map(([name, values]) => [name, { ...values }]))
}

function toggle(plugins: string[], id: string, on: boolean) {
  if (on) {
    ensure(plugins, id)
  } else {
    remove(plugins, id)
  }
}

function ensure(plugins: string[], id: string) {
  if (!plugins.includes(id)) {
    plugins.push(id)
  }
}

function remove(plugins: string[], id: string) {
  const index = plugins.indexOf(id)
  if (index >= 0) {
    plugins.splice(index, 1)
  }
}

function same(left: ComputeParams, right: ComputeParams): boolean {
  return JSON.stringify(left) === JSON.stringify(right)
}
