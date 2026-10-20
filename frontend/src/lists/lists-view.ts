export const WIDE_LISTS = 1600

export function listTabs(workspace: string, wide: boolean, plugins: string[] = []): string[] {
  const own = workspace === 'day' ? ['orders', 'engineers', 'schedule', 'events'] : workspace === 'planning' ? ['orders', 'engineers', 'schedule'] : ['orders', 'engineers']
  const tabs = workspace === 'analysis' ? own : [...own, ...plugins]
  return wide ? tabs.filter((tab) => tab !== 'orders') : tabs
}

const TAB_MOVES: Record<string, (index: number, count: number) => number> = {
  ArrowRight: (index) => index + 1,
  ArrowLeft: (index) => index - 1,
  Home: () => 0,
  End: (_, count) => count - 1,
}

export function nextTab(tabs: string[], current: string, key: string): string | null {
  const move = TAB_MOVES[key]
  if (move === undefined) {
    return null
  }

  const index = move(tabs.indexOf(current), tabs.length)
  return tabs[(index + tabs.length) % tabs.length]
}
