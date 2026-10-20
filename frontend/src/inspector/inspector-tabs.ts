import type { Selection as EditorSelection } from '../kernel/types'
import type { Selection } from '../types'

export type InspectorItem = NonNullable<Selection>

export const TAB_LIMIT = 4

export const sameItem = (a: InspectorItem | null, b: InspectorItem | null): boolean => a?.kind === b?.kind && a?.id === b?.id

export const tabKey = (item: InspectorItem) => `${item.kind}:${item.id}`

export const homeHolds = (homeOver: string | null, selected: InspectorItem | null): boolean => homeOver !== null && selected !== null && homeOver === tabKey(selected)

export function inspectedItem(selection: EditorSelection): InspectorItem | null {
  if (selection.orders.length > 0) {
    return { kind: 'order', id: selection.orders[0] }
  }
  if (selection.engineers.length > 0) {
    return { kind: 'engineer', id: selection.engineers[0] }
  }
  return null
}

export function rememberTab(tabs: InspectorItem[], item: InspectorItem, limit = TAB_LIMIT): InspectorItem[] {
  if (tabs.some((tab) => sameItem(tab, item))) {
    return tabs
  }
  return [...tabs, item].slice(-limit)
}

export function closeTab(tabs: InspectorItem[], item: InspectorItem, active: InspectorItem | null) {
  const index = tabs.findIndex((tab) => sameItem(tab, item))
  const rest = tabs.filter((tab) => !sameItem(tab, item))
  if (!sameItem(item, active)) {
    return { tabs: rest, next: active }
  }
  return { tabs: rest, next: rest[index] ?? rest[index - 1] ?? null }
}
