import { useEffect, useMemo, useState } from 'react'
import { KernelError, plugins } from './client'
import type { PluginStatus } from './types'

export type KernelState = 'off' | 'loading' | 'on'

export interface KernelSnapshot {
  state: KernelState
  plugins: PluginStatus[]
}

export interface Kernel extends KernelSnapshot {
  enabled: (id: string) => boolean
}

const LOADING: KernelSnapshot = { state: 'loading', plugins: [] }
const OFF: KernelSnapshot = { state: 'off', plugins: [] }

export const KERNEL_OFF: Kernel = kernelOf(OFF)

export function useKernel(planId: string | null): Kernel {
  const [snapshot, setSnapshot] = useState(LOADING)

  useEffect(() => {
    let current = true
    loadKernel(planId).then((next) => {
      if (current) {
        setSnapshot(next)
      }
    })
    return () => {
      current = false
    }
  }, [planId])

  return useMemo(() => kernelOf(snapshot), [snapshot])
}

export async function loadKernel(planId: string | null): Promise<KernelSnapshot> {
  try {
    const statuses = await planPlugins(planId)
    return Array.isArray(statuses) && statuses.every(isStatus) ? { state: 'on', plugins: statuses } : OFF
  } catch {
    return OFF
  }
}

export function kernelOf(snapshot: KernelSnapshot): Kernel {
  const enabled = new Set(snapshot.plugins.filter((status) => status.enabled).map((status) => status.manifest.id))
  return { ...snapshot, enabled: (id) => enabled.has(id) }
}

async function planPlugins(planId: string | null): Promise<PluginStatus[]> {
  try {
    return await plugins(planId)
  } catch (error) {
    if (planId !== null && error instanceof KernelError && error.reasons[0]?.key === 'kernel.plan.missing') {
      return plugins()
    }
    throw error
  }
}

function isStatus(value: unknown): boolean {
  const status = value as { enabled?: unknown; manifest?: { id?: unknown; frontend?: unknown } } | null
  return (
    typeof status?.enabled === 'boolean' &&
    typeof status.manifest?.id === 'string' &&
    typeof status.manifest.frontend === 'boolean'
  )
}
