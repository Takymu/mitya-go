import * as client from '../kernel/client'
import { KernelError } from '../kernel/client'
import type { FieldArgs, KernelQueries, Message } from '../kernel/types'
import { readField } from './field'

export type Transport = Pick<typeof client, 'query' | 'command' | 'startOperation' | 'operation' | 'cancelOperation'>
export type QueryName = keyof KernelQueries
export type QueryArgs<N extends QueryName> = KernelQueries[N]['args']
export type QueryResult<N extends QueryName> = KernelQueries[N]['result']

export interface Loaded<T> {
  state: 'loading' | 'ready' | 'error' | 'off'
  data: T | null
  error: Message | null
}

export interface DataStore {
  transport: Transport
  read<N extends QueryName>(name: N, args: QueryArgs<N>): Loaded<QueryResult<N>>
  load<N extends QueryName>(name: N, args: QueryArgs<N>): Promise<Loaded<QueryResult<N>>>
  invalidate(): void
  refresh<N extends QueryName>(name: N, args: QueryArgs<N>): void
  revision(): number
  subscribeRevision(listener: () => void): () => void
  session<T>(key: string, create: () => T): T
  deleteSession(key: string, session: unknown): void
  subscribe(key: string, listener: () => void): () => void
  emit(key: string): void
}

interface Entry {
  name: QueryName
  args: object
  result: Loaded<unknown>
  stale: boolean
  generation: number
  promise: Promise<void>
}

export const UNREACHABLE: Message = { key: 'ui.data.unreachable', params: {} }
export const FAILED: Message = { key: 'ui.data.failed', params: {} }
export const kernelTransport: Transport = client

const MAX_ENTRIES = 64
const NO_ANSWER = new Set([0, 502, 503, 504])
const LOADING: Loaded<never> = { state: 'loading', data: null, error: null }
const OFF: Loaded<never> = { state: 'off', data: null, error: null }

export function createDataStore(transport: Transport = kernelTransport): DataStore {
  const entries = new Map<string, Entry>()
  const sessions = new Map<string, unknown>()
  const listeners = new Map<string, Set<() => void>>()
  const revisions = new Set<() => void>()
  let revision = 0

  function emit(key: string) {
    for (const listener of listeners.get(key) ?? []) {
      listener()
    }
  }

  function bump() {
    revision += 1
    for (const listener of revisions) {
      listener()
    }
  }

  function entryOf(name: QueryName, args: object): Entry {
    const key = queryKey(name, args)
    let entry = entries.get(key)
    if (entry === undefined) {
      entry = { name, args, result: LOADING, stale: true, generation: 0, promise: Promise.resolve() }
      entries.set(key, entry)
      forgetOld()
    }
    if (entry.stale) {
      request(key, entry)
    }
    return entry
  }

  function request(key: string, entry: Entry) {
    entry.stale = false
    const generation = ++entry.generation
    const settle = (result: Loaded<unknown>) => {
      if (generation === entry.generation) {
        entry.result = result
        emit(key)
      }
    }
    const response = entry.name === 'kernel.field'
      ? readField(transport, entry.args as FieldArgs)
      : transport.query(entry.name, entry.args as Record<string, unknown>)
    entry.promise = response.then(
      (data) => settle({ state: 'ready', data, error: null }),
      (error: unknown) => settle(failed(error, entry.result.data)),
    )
  }

  function retryFailed(key: string) {
    const entry = entries.get(key)
    if (entry?.result.state === 'error') {
      request(key, entry)
    }
  }

  function forgetOld() {
    for (const key of entries.keys()) {
      if (entries.size <= MAX_ENTRIES) {
        return
      }
      if (!listeners.get(key)?.size) {
        entries.delete(key)
      }
    }
  }

  return {
    transport,
    emit,
    read<N extends QueryName>(name: N, args: QueryArgs<N>) {
      return entryOf(name, args).result as Loaded<QueryResult<N>>
    },
    async load<N extends QueryName>(name: N, args: QueryArgs<N>) {
      retryFailed(queryKey(name, args))
      for (;;) {
        const entry = entryOf(name, args)
        const promise = entry.promise
        await promise
        if (promise === entry.promise && !entry.stale) {
          return entry.result as Loaded<QueryResult<N>>
        }
      }
    },
    invalidate() {
      for (const [key, entry] of entries) {
        entry.stale = true
        if (listeners.get(key)?.size) {
          request(key, entry)
        }
      }
      bump()
    },
    revision() {
      return revision
    },
    subscribeRevision(listener) {
      revisions.add(listener)
      return () => {
        revisions.delete(listener)
      }
    },
    refresh(name, args) {
      const key = queryKey(name, args)
      const entry = entries.get(key)
      if (entry) {
        request(key, entry)
      } else {
        entryOf(name, args)
      }
    },
    session<T>(key: string, create: () => T): T {
      if (!sessions.has(key)) {
        sessions.set(key, create())
      }
      return sessions.get(key) as T
    },
    deleteSession(key, session) {
      if (sessions.get(key) === session) {
        sessions.delete(key)
      }
    },
    subscribe(key, listener) {
      const set = listeners.get(key) ?? new Set()
      if (set.size === 0) {
        retryFailed(key)
      }
      listeners.set(key, set.add(listener))
      return () => {
        set.delete(listener)
        if (set.size === 0 && listeners.get(key) === set) {
          listeners.delete(key)
        }
      }
    },
  }
}

export function queryKey(name: string, args: object): string {
  return `${name} ${JSON.stringify(args)}`
}

export function messageOf(error: unknown): Message {
  if (!(error instanceof KernelError)) {
    return FAILED
  }
  return error.reasons[0] ?? (isLost(error) ? UNREACHABLE : FAILED)
}

export function isLost(error: unknown): boolean {
  return error instanceof KernelError && NO_ANSWER.has(error.status)
}

function failed(error: unknown, data: unknown): Loaded<unknown> {
  const absent = error instanceof KernelError && error.status === 404 && error.reasons.length === 0
  return absent ? OFF : { state: 'error', data, error: messageOf(error) }
}
