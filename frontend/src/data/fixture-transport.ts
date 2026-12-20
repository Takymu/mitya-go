import { KernelError } from '../kernel/client'
import cardView from '../kernel/fixtures/card-view.json'
import compareView from '../kernel/fixtures/compare-view.json'
import dayView from '../kernel/fixtures/day-view.json'
import fieldView from '../kernel/fixtures/field-view.json'
import pathsView from '../kernel/fixtures/paths-view.json'
import planTree from '../kernel/fixtures/plan-tree.json'
import planView from '../kernel/fixtures/plan-view.json'
import settingsView from '../kernel/fixtures/settings-view.json'
import type { Actor, Committed, Operation } from '../kernel/types'
import type { QueryName, QueryResult, Transport } from './store'

type Wire<T> = unknown extends T
  ? T
  : T extends string
    ? string
    : T extends number
      ? number
      : T extends boolean
        ? boolean
        : T extends null
          ? null
          : T extends readonly (infer Item)[]
            ? Wire<Item>[]
            : string extends keyof T
              ? { [key: string]: Wire<T[keyof T]> | undefined }
              : { [K in keyof T]: Wire<T[K]> }

const FIXTURES = {
  'kernel.plan': planView,
  'kernel.day': dayView,
  'kernel.tree': planTree,
  'kernel.compare': compareView,
  'kernel.paths': pathsView,
  'kernel.card': cardView,
  'kernel.settings': settingsView,
  'kernel.field': fieldView,
} satisfies { [N in QueryName]: Wire<QueryResult<N>> }

const ACTOR: Actor = { kind: 'session', id: 'fixtures', subject: null }
const DAY_IDS = new Set(planTree.folders.flatMap((folder) => folder.days.map((node) => node.day.id)))
const PLAN_IDS = new Set(planTree.folders.flatMap((folder) => folder.days.flatMap((node) => node.plans.map((row) => row.plan.id))))

export function fixture<N extends QueryName>(name: N): QueryResult<N> {
  return structuredClone(FIXTURES[name]) as unknown as QueryResult<N>
}

export function fixtureTransport(
  overrides: Partial<Transport> = {},
  extra: { days?: string[]; plans?: string[] } = {},
): Transport {
  let seq = 0
  const days = new Set([...DAY_IDS, ...(extra.days ?? [])])
  const plans = new Set([...PLAN_IDS, ...(extra.plans ?? [])])
  const { day, plan } = planView
  const computed: Committed = { seq: 0, day_id: day.id, plan_id: plan.id, version: plan.version, result: {} }

  function finished(id: string, kind: string, state: Operation['state']): Operation {
    const result = state === 'done' ? JSON.stringify(computed) : null
    return { id, kind, actor: ACTOR, state, progress: state === 'done' ? 1 : null, message: null, result }
  }

  function known(call: { day_id?: string | null; plan_id?: string | null; a?: string; b?: string }) {
    if (call.day_id != null && !days.has(call.day_id)) {
      throw new KernelError(404, { reasons: [{ key: 'kernel.day.missing', params: { day: call.day_id } }] })
    }
    for (const planId of [call.plan_id, call.a, call.b]) {
      if (planId != null && !plans.has(planId)) {
        throw new KernelError(404, { reasons: [{ key: 'kernel.plan.missing', params: { plan: planId } }] })
      }
    }
  }

  return {
    async query<T>(name: string, args: Record<string, unknown>) {
      if (!(name in FIXTURES)) {
        throw new KernelError(422, { reasons: [{ key: 'kernel.query.unknown', params: { name } }] })
      }
      known(args)
      return fixture(name as QueryName) as T
    },
    async command(call) {
      known(call)
      seq += 1
      const version = call.expected_version == null ? null : call.expected_version + 1
      return { seq, day_id: call.day_id ?? day.id, plan_id: call.plan_id ?? null, version, result: {} }
    },
    startOperation: async (name, call) => {
      known(call)
      return finished(`op-${name}`, name, 'done')
    },
    operation: async (id) => finished(id, id.replace(/^op-/, ''), 'done'),
    cancelOperation: async (id) => finished(id, id.replace(/^op-/, ''), 'cancelled'),
    ...overrides,
  }
}
