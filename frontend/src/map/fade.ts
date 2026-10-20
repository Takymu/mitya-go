import type { EngineerFocus } from '../colors'

export interface MapFadeState {
  affected: ReadonlySet<string> | null
  hoverEngineer: string | null
  dimmed: ReadonlySet<string>
  loneOrder: boolean
  focus: Pick<EngineerFocus, 'active' | 'dimmed'>
  focusedEngineer: string | null
  group: ReadonlySet<string> | null
}

export function mapFaded(engineerId: string, state: MapFadeState): boolean {
  if (state.affected) {
    return !state.affected.has(engineerId)
  }
  if (state.hoverEngineer) {
    return state.hoverEngineer !== engineerId
  }
  if (state.dimmed.has(engineerId)) {
    return true
  }
  if (state.loneOrder) {
    return true
  }
  if (state.focus.active) {
    return state.focus.dimmed(engineerId)
  }
  if (state.focusedEngineer !== null) {
    return state.focusedEngineer !== engineerId
  }
  return state.group !== null && !state.group.has(engineerId)
}
