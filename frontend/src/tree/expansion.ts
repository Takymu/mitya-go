import { isRecord, storedValue } from './stored-value'

export const EXPANSION_KEY = 'tree-expansion'

const stored = storedValue(EXPANSION_KEY, parseExpansion)

export function useDayExpansion(id: string): [boolean, () => void] {
  const expansion = stored.use()
  const open = expansion[id] ?? true

  return [open, () => stored.write({ ...stored.read(), [id]: !open })]
}

function parseExpansion(raw: unknown): Record<string, boolean> {
  if (!isRecord(raw)) {
    return {}
  }

  return Object.fromEntries(Object.entries(raw).filter((entry): entry is [string, boolean] => typeof entry[1] === 'boolean'))
}
