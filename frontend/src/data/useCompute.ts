import { useCallback, useContext, useSyncExternalStore } from 'react'
import { requestId, type CommandInput } from '../kernel/client'
import type { Committed, Message, Operation } from '../kernel/types'
import { DataContext } from './hooks'
import { rememberCompute } from './last-compute'
import { isLost, messageOf, type DataStore } from './store'

export const COMPUTE = 'kernel.compute'
export const POLL_MS = 500

export type ComputeParams = Omit<CommandInput, 'name'>

export interface ComputeStatus {
  state: 'idle' | Operation['state']
  progress: number | null
  message: Message | null
  planId: string | null
  dayId?: string | null
}

export interface Compute extends ComputeStatus {
  start(): Promise<void>
  cancel(): Promise<void>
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

  function show(next: ComputeStatus) {
    status = { ...next, dayId: next.dayId ?? params.day_id ?? null }
    store.emit(key)
    rememberCompute(status)
  }

  function follow(operation: Operation) {
    operationId = operation.id
    const done = operation.state === 'done'
    const planId = done ? planOf(operation.result) : null
    show({ state: operation.state, progress: operation.progress, message: operation.message, planId })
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

  return {
    status: () => status,
    async start() {
      if (status.state === 'running') {
        return
      }
      operationId = null
      const id = lostStart ?? requestId()
      show({ ...IDLE, state: 'running' })
      try {
        const operation = await store.transport.startOperation(COMPUTE, params, id)
        lostStart = null
        follow(operation)
      } catch (error) {
        lostStart = isLost(error) ? id : null
        show({ ...IDLE, state: 'failed', message: messageOf(error) })
      }
    },
    async cancel() {
      if (status.state !== 'running' || operationId === null) {
        return
      }
      await store.transport.cancelOperation(operationId).catch(() => undefined)
    },
  }
}

function planOf(result: string | null): string | null {
  try {
    const committed = JSON.parse(result ?? 'null') as Committed | null
    return committed?.plan_id ?? null
  } catch {
    return null
  }
}
