import { stopsByOrder, type ChangeKind, type StopRef } from '../../derive'
import type { AnalysisPair } from '../../shell/editor-context'
import { minutes } from '../../time'
import type { Matched, Plan, Scenario } from '../../types'
import { BASELINE } from '../../useComparedPlans'
import { shownPair, type ShownPair } from '../PlanPicker'

export interface Side {
  plan: Plan
  scenario: Scenario
}

export interface ComparedSides {
  pair: ShownPair
  a: Side
  b: Side
}

export interface SidesSource {
  current: Plan
  proposal: Side | null
  analysisPair: AnalysisPair
  byId: Record<string, Matched>
}

export function sourceOf(id: string, currentId: string, proposal: Side | null): string | null {
  if (id === proposal?.plan.id) {
    return null
  }
  return id === BASELINE ? currentId : id
}

export function sideOf(id: string, currentId: string, proposal: Side | null, byId: Record<string, Matched>): Side | null {
  if (proposal !== null && id === proposal.plan.id) {
    return proposal
  }
  const matched = byId[id === BASELINE ? currentId : id]
  if (matched === undefined) {
    return null
  }
  const plan = id === BASELINE ? matched.baseline : matched.optimized
  return plan === null ? null : { plan, scenario: matched.scenario }
}

export function comparedSides({ current, proposal, analysisPair, byId }: SidesSource): ComparedSides | null {
  const pair = shownPair(analysisPair, current.id, proposal?.plan.id ?? null)
  const a = sideOf(pair.a, current.id, proposal, byId)
  const b = sideOf(pair.b, current.id, proposal, byId)
  return a && b ? { pair, a, b } : null
}

export interface ComparedChange {
  orderId: string
  before: StopRef | null
  after: StopRef | null
  kinds: ChangeKind[]
  shiftMin: number | null
}

export function compareChange(before: Plan, after: Plan, orderId: string): ComparedChange | null {
  const was = stopsByOrder(before)[orderId] ?? null
  const now = stopsByOrder(after)[orderId] ?? null
  if (was === null && now === null) {
    return null
  }
  const kinds: ChangeKind[] = []
  if (was !== null && now !== null) {
    if (was.engineerId !== now.engineerId) {
      kinds.push('engineer')
    } else {
      if (was.position !== now.position) {
        kinds.push('position')
      }
      if (was.stop.start !== now.stop.start) {
        kinds.push('time')
      }
    }
  }
  const shiftMin = was !== null && now !== null ? minutes(now.stop.start) - minutes(was.stop.start) : null
  return { orderId, before: was, after: now, kinds, shiftMin }
}
