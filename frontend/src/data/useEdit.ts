import { useCallback, useContext, useSyncExternalStore } from 'react'
import { KernelError, requestId, type CommandInput } from '../kernel/client'
import type { Committed, Message, PlanArgs, Violation } from '../kernel/types'
import { useUrlState } from '../state/useUrlState'
import { DataContext } from './hooks'
import { FAILED, isLost, messageOf, type DataStore } from './store'

export type EditState = 'idle' | 'sending' | 'lost' | 'conflict' | 'rejected'

export interface EditCall {
  name: string
  args?: Record<string, unknown>
  at?: number | null
}

export interface EditStatus {
  state: EditState
  reasons: Message[]
  violations: Violation[]
}

export interface Edit extends EditStatus {
  run(call: EditCall): Promise<Committed | null>
  retry(): Promise<Committed | null>
  reload(): void
}

interface EditSession extends Omit<Edit, keyof EditStatus> {
  status(): EditStatus
}

const IDLE: EditStatus = { state: 'idle', reasons: [], violations: [] }
const SENDING: EditStatus = { state: 'sending', reasons: [], violations: [] }
const NO_DAY: Message = { key: 'ui.data.no-day', params: {} }

export function useEdit(target?: PlanArgs | null): Edit {
  const store = useContext(DataContext)
  const [{ day, plan }] = useUrlState()
  const targetDay = target === undefined ? day : target?.day_id ?? null
  const targetPlan = target === undefined ? plan : target?.plan_id ?? null
  const key = `edit ${JSON.stringify([targetDay, targetPlan])}`
  const session = store.session(key, () => editSession(store, key, targetDay === null ? null : { day_id: targetDay, plan_id: targetPlan }))
  const subscribe = useCallback((listener: () => void) => store.subscribe(key, listener), [store, key])
  const status = useSyncExternalStore(subscribe, session.status, session.status)
  return { ...status, run: session.run, retry: session.retry, reload: session.reload }
}

function editSession(store: DataStore, key: string, plan: PlanArgs | null): EditSession {
  let status = IDLE
  let lost: { call: CommandInput; id: string } | null = null
  let queue: Promise<unknown> = Promise.resolve()

  function show(next: EditStatus) {
    status = next
    store.emit(key)
  }

  function queued(work: () => Promise<Committed | null>): Promise<Committed | null> {
    const next = queue.then(work)
    queue = next.catch(() => null)
    return next
  }

  async function prepared(edit: EditCall): Promise<CommandInput | null> {
    if (plan === null) {
      show({ state: 'rejected', reasons: [NO_DAY], violations: [] })
      return null
    }
    const view = await store.load('kernel.plan', plan)
    if (view.state !== 'ready' || view.data === null) {
      show({ state: 'rejected', reasons: [view.error ?? FAILED], violations: [] })
      return null
    }
    const { day, plan: current } = view.data
    return { ...edit, day_id: day.id, plan_id: current?.id ?? null, expected_version: current?.version ?? null }
  }

  async function send(call: CommandInput, id: string): Promise<Committed | null> {
    show(SENDING)
    try {
      const committed = await store.transport.command(call, id)
      lost = null
      show(IDLE)
      store.invalidate()
      return committed
    } catch (error) {
      lost = stateOf(error) === 'lost' ? { call, id } : null
      show(failure(error))
      return null
    }
  }

  return {
    status: () => status,
    run: (edit) =>
      queued(async () => {
        const call = await prepared(edit)
        return call === null ? null : send(call, requestId())
      }),
    retry: () => queued(async () => (lost === null ? null : send(lost.call, lost.id))),
    reload() {
      lost = null
      show(IDLE)
      store.invalidate()
    },
  }
}

function failure(error: unknown): EditStatus {
  const known = error instanceof KernelError
  return {
    state: stateOf(error),
    reasons: known && error.reasons.length > 0 ? error.reasons : [messageOf(error)],
    violations: known ? error.violations : [],
  }
}

function stateOf(error: unknown): EditState {
  if (!(error instanceof KernelError)) {
    return 'rejected'
  }
  if (isLost(error)) {
    return 'lost'
  }
  return error.status === 409 ? 'conflict' : 'rejected'
}
