import { useSyncExternalStore } from 'react'

export type KeyStore = Pick<Storage, 'getItem' | 'setItem'>

export interface StoredValue<T> {
  read: () => T
  write: (value: T) => void
  use: () => T
}

export function browserStore(): KeyStore | null {
  try {
    return typeof localStorage === 'undefined' ? null : localStorage
  } catch {
    return null
  }
}

export function readJson(store: KeyStore | null, key: string): unknown {
  try {
    const text = store?.getItem(key) ?? null
    return text === null ? null : JSON.parse(text)
  } catch {
    return null
  }
}

export function writeJson(store: KeyStore | null, key: string, value: unknown): void {
  try {
    store?.setItem(key, JSON.stringify(value))
  } catch {
    return
  }
}

export function storedValue<T>(key: string, parse: (raw: unknown) => T): StoredValue<T> {
  const listeners = new Set<() => void>()
  let cached: { text: string | null; value: T } | null = null

  const read = () => {
    const text = rawText(key)
    if (cached === null || cached.text !== text) {
      cached = { text, value: parse(readJson(browserStore(), key)) }
    }
    return cached.value
  }

  const write = (value: T) => {
    writeJson(browserStore(), key, value)
    cached = { text: rawText(key), value }
    for (const listener of listeners) {
      listener()
    }
  }

  const subscribe = (listener: () => void) => {
    listeners.add(listener)
    return () => {
      listeners.delete(listener)
    }
  }

  return { read, write, use: () => useSyncExternalStore(subscribe, read, read) }
}

function rawText(key: string): string | null {
  try {
    return browserStore()?.getItem(key) ?? null
  } catch {
    return null
  }
}

export function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null && !Array.isArray(value)
}
