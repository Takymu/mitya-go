import { useSyncExternalStore } from 'react'
import type { UrlState } from '../kernel/types'
import { readUrlState, writeUrlState } from './url-state'

export type UrlUpdate = UrlState | ((previous: UrlState) => UrlState)

const listeners = new Set<() => void>()
let cached: { search: string; state: UrlState } | null = null

export function useUrlState(): readonly [UrlState, (update: UrlUpdate) => void] {
  const state = useSyncExternalStore(subscribe, currentUrlState, currentUrlState)
  return [state, updateUrlState] as const
}

export function currentUrlState(): UrlState {
  const search = window.location.search
  if (cached === null || cached.search !== search) {
    cached = { search, state: readUrlState(search) }
  }

  return cached.state
}

export function updateUrlState(update: UrlUpdate): void {
  const next = typeof update === 'function' ? update(currentUrlState()) : update
  const { pathname, search, hash } = window.location
  const written = writeUrlState(next, search)
  if (written === search) {
    return
  }

  window.history.replaceState(window.history.state, '', pathname + written + hash)
  notify()
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener)
  if (listeners.size === 1) {
    window.addEventListener('popstate', notify)
  }

  return () => {
    listeners.delete(listener)
    if (listeners.size === 0) {
      window.removeEventListener('popstate', notify)
    }
  }
}

function notify() {
  for (const listener of listeners) {
    listener()
  }
}
