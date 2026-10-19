import type { EngineerState } from '../sim'

export interface CursorStates {
  engineers: Record<string, EngineerState>
  pendingOrders: Set<string>
}

export function useCursorStates(_at: number | null): CursorStates | null {
  return null
}
