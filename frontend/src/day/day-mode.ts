import { useEffect, useSyncExternalStore } from 'react'

import type { Kernel } from '../kernel/useKernel'

export type DayMode = 'simulation' | 'execution'

export const FIELD_EVENTS = 'field-events'

export const ENGINEER_LINK = 'engineer-link'

const listeners = new Set<() => void>()
let mode: DayMode = 'simulation'
let decisionCards = 0

export function missingFieldRequirement(kernel: Kernel): 'field-source' | 'engineer-link' | null {
  const enabled = kernel.plugins.filter((status) => status.enabled)
  if (!enabled.some((status) => (status.manifest.provides ?? []).includes(FIELD_EVENTS))) {
    return 'field-source'
  }
  return enabled.some((status) => status.manifest.id === ENGINEER_LINK) ? null : 'engineer-link'
}

export function hasFieldEvents(kernel: Kernel): boolean {
  return missingFieldRequirement(kernel) === null
}

export function useDayMode(kernel: Kernel): DayMode {
  const chosen = useSyncExternalStore(subscribe, currentMode, currentMode)
  return hasFieldEvents(kernel) ? chosen : 'simulation'
}

export function setDayMode(next: DayMode): void {
  mode = next
  notify()
}

export function useShowsDecision(): void {
  useEffect(() => {
    decisionCards += 1
    notify()
    return () => {
      decisionCards -= 1
      notify()
    }
  }, [])
}

export function useDecisionShown(): boolean {
  return useSyncExternalStore(subscribe, decisionShown, decisionShown)
}

function notify(): void {
  for (const listener of listeners) {
    listener()
  }
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

function currentMode(): DayMode {
  return mode
}

function decisionShown(): boolean {
  return decisionCards > 0
}
