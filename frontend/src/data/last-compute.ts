import { useSyncExternalStore } from 'react'

import type { Compute, ComputeStatus } from './useCompute'

type LastCompute = ComputeStatus & { cancel?: Compute['cancel'] }

let last: LastCompute | null = null
const listeners = new Set<() => void>()

export function rememberCompute(status: ComputeStatus, cancel?: Compute['cancel']): void {
  last = { ...status, cancel }
  for (const listener of listeners) {
    listener()
  }
}

export function useLastCompute(): LastCompute | null {
  return useSyncExternalStore(subscribe, current, current)
}

export function lastCompute(): LastCompute | null {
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

function current(): LastCompute | null {
  return last
}
