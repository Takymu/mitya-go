import { createElement } from 'react'
import { renderToString } from 'react-dom/server'
import { vi } from 'vitest'
import { DataContext } from '../../src/data/hooks'
import type { DataStore } from '../../src/data/store'

export function render<T>(store: DataStore, hook: () => T): T {
  const seen: T[] = []
  function Probe() {
    seen.push(hook())
    return null
  }
  renderToString(createElement(DataContext.Provider, { value: store }, createElement(Probe)))
  return seen[seen.length - 1]
}

export function settle(): Promise<void> {
  return new Promise((resolve) => setTimeout(resolve, 0))
}

export function atUrl(search: string) {
  vi.stubGlobal('window', { location: { search, pathname: '/', hash: '' } })
}
