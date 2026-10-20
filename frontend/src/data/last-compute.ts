import { useSyncExternalStore } from 'react'

import type { ComputeStatus } from './useCompute'

let last: ComputeStatus | null = null
const listeners = new Set<() => void>()

export function rememberCompute(status: ComputeStatus): void {
  last = status
  for (const listener of listeners) {
    listener()
  }
}

export function useLastCompute(): ComputeStatus | null {
  return useSyncExternalStore(subscribe, current, current)
}

export function lastCompute(): ComputeStatus | null {
  return last
}

export function forgetCompute(): void {
  last = null
  for (const listener of listeners) {
    listener()
  }
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  return () => listeners.delete(listener)
}

function current(): ComputeStatus | null {
  return last
}
