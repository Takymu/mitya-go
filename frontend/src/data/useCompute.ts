import { useCallback, useContext, useSyncExternalStore } from 'react'
import { requestId, type CommandInput } from '../kernel/client'
import type { Committed, EngineerView, Message, Metric, Operation, OrderView, Plan, Route, Unplaced } from '../kernel/types'
import { DataContext } from './hooks'
import { rememberCompute } from './last-compute'
import { isLost, messageOf, type DataStore } from './store'

export const COMPUTE = 'kernel.compute'
export const POLL_MS = 500

export type ComputeParams = Omit<CommandInput, 'name'>

export interface ComputePreview {
  variant_index: number
  name: string
  plan: Plan
  metrics: Metric[]
  routes: Record<string, Route>
  unassigned: Unplaced[]
  orders: OrderView[]
  engineers: EngineerView[]
}

export interface ComputeVariants {
  variant_total: number
  variant_index: number
  variant_label: string
  previews: ComputePreview[]
  variants?: ComputeVariant[]
}

export interface ComputeVariant {
  index: number
  name: string
  state: 'queued' | 'running' | 'done' | 'cancelled' | 'failed'
  progress: number
  remaining_s: number
}

export interface ComputeStatus {
  state: 'idle' | Operation['state']
  progress: number | null
  message: Message | null
  planId: string | null
  dayId?: string | null
  variants?: ComputeVariants | null
}

export interface Compute extends ComputeStatus {
  start(): Promise<boolean | void>
  cancel(variantIndex?: number): Promise<void>
}

interface Computation extends Omit<Compute, keyof ComputeStatus> {
  status(): ComputeStatus
}

const IDLE: ComputeStatus = { state: 'idle', progress: null, message: null, planId: null }

export function useCompute(params: ComputeParams): Compute {
  const store = useContext(DataContext)
  const key = `compute ${JSON.stringify(params)}`
  const session = store.session(key, () => computation(store, key, params))
  const subscribe = useCallback((listener: () => void) => store.subscribe(key, listener), [store, key])
  const status = useSyncExternalStore(subscribe, session.status, session.status)
  return { ...status, start: session.start, cancel: session.cancel }
}

function computation(store: DataStore, key: string, params: ComputeParams): Computation {
  let status = IDLE
  let operationId: string | null = null
  let lostStart: string | null = null
  let pendingCancel = false
  let pendingVariant: number | undefined

  function show(next: ComputeStatus) {
    status = { ...next, dayId: next.dayId ?? params.day_id ?? null }
    store.emit(key)
    rememberCompute(status, cancel)
  }

  function follow(operation: Operation) {
    operationId = operation.id
    const done = operation.state === 'done'
    const planId = done ? planOf(operation.result) : null
    const variants = done ? null : variantsOf(operation.result)
    show({ state: operation.state, progress: operation.progress, message: operation.message, planId, variants })
    if (operation.state === 'running') {
      setTimeout(poll, POLL_MS, operation.id)
    }
    if (done) {
      store.invalidate()
    }
  }

  async function poll(id: string) {
    try {
      follow(await store.transport.operation(id))
    } catch (error) {
      if (isLost(error)) {
        setTimeout(poll, POLL_MS, id)
        return
      }
      show({ ...status, state: 'failed', message: messageOf(error) })
    }
  }

  async function cancel(variantIndex?: number) {
    if (status.state !== 'running') {
      return
    }
    if (operationId === null) {
      pendingCancel = true
      pendingVariant = variantIndex
      return
    }
    await store.transport.cancelOperation(operationId, variantIndex).catch(() => undefined)
  }

  return {
    status: () => status,
    async start() {
      if (status.state === 'running') {
        return false
      }
      operationId = null
      pendingCancel = false
      const id = lostStart ?? requestId()
      show({ ...IDLE, state: 'running' })
      try {
        const operation = await store.transport.startOperation(COMPUTE, params, id)
        lostStart = null
        follow(operation)
        if (pendingCancel) {
          await cancel(pendingVariant)
        }
        return operation.state !== 'failed' && operation.state !== 'cancelled'
      } catch (error) {
        lostStart = isLost(error) ? id : null
        show({ ...IDLE, state: 'failed', message: messageOf(error) })
        return false
      }
    },
    cancel,
  }
}

function variantsOf(result: string | null): ComputeVariants | null {
  try {
    const value = JSON.parse(result ?? 'null') as ComputeVariants | null
    return value !== null && Array.isArray(value.previews) ? value : null
  } catch {
    return null
  }
}

export function computeProgressMessage(compute: ComputeStatus): Message {
  const variants = compute.variants
  return variants?.variant_label
    ? { key: 'ui.shell.run.variant', params: { name: variants.variant_label, index: variants.variant_index, total: variants.variant_total } }
    : { key: 'ui.shell.run.plan', params: {} }
}

export function computeRemaining(compute: ComputeStatus): number | null {
  const value = compute.message?.params.remaining_s
  return typeof value === 'number' && Number.isFinite(value) ? Math.max(0, Math.ceil(value)) : null
}

function planOf(result: string | null): string | null {
  try {
    const committed = JSON.parse(result ?? 'null') as Committed | null
    return committed?.plan_id ?? null
  } catch {
    return null
  }
}
