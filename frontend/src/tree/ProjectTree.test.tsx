// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'

import type { TreePlan, TreeProject } from './project-tree'
import type { Projects } from './useProjects'
import { PlanList } from './ProjectTree'

const { compare, owners, dialogs } = vi.hoisted(() => ({
  compare: vi.fn(), owners: [] as string[], dialogs: [] as { dayId: string; accepted: string | null }[],
}))
vi.mock('../shell/editor-context', () => ({ useEditor: () => ({ actions: { compare, selectForExecution: vi.fn() }, sim: { playing: false }, busy: false, review: null }) }))
vi.mock('../i18n/I18nProvider', () => ({ useT: () => (key: string) => key }))
vi.mock('./PlanRow', () => ({ PlanRow: ({ plan, onCompare, onSelect }: { plan: TreePlan; onCompare: (() => void) | null; onSelect: (() => void) | null }) => <div data-plan={plan.id}><button onClick={onCompare ?? undefined}>compare</button><button onClick={onSelect ?? undefined}>select</button></div> }))
vi.mock('./PlanActions', () => ({ PlanActions: ({ children, dayId }: { children: React.ReactNode; dayId: string }) => { owners.push(dayId); return <li>{children}</li> } }))
vi.mock('./PlanAcceptanceDialog', () => ({ PlanAcceptanceDialog: ({ dayId, accepted }: { dayId: string; accepted: TreePlan | null }) => { dialogs.push({ dayId, accepted: accepted?.id ?? null }); return <div data-testid="accept-dialog" /> } }))

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

const row = (id: string, status: TreePlan['status']): TreePlan => ({ id, name: id, status, baseline: false, running: false, summary: null, engine: null, kind: 'plan' })
const day = (id: string, plans: TreePlan[]): TreeProject => ({ id, title: id, date: '2026-10-20', zone: null, zoneTitle: null, plans })

it('uses the visible day for acceptance, comparison, and plan actions', () => {
  const host = document.createElement('div')
  const root = createRoot(host)
  const a = day('a', [row('a-selected', 'selected')])
  const b = day('b', [row('b-selected', 'selected'), row('b-draft', 'draft')])
  const data = { projects: [a, b], currentId: 'a', currentPlanId: 'a-selected', fromKernel: true, kernelDays: new Set(['a', 'b']), open: vi.fn(), hover: vi.fn(), refreshSaved: vi.fn() } as unknown as Projects
  act(() => root.render(<PlanList plans={b.plans} data={data} dayId="b" label="Планы B" />))
  expect(host.querySelector('[data-plan="b-selected"]')).not.toBeNull()
  expect(host.querySelector('[data-plan="a-selected"]')).toBeNull()
  expect(owners).toEqual(['b', 'b'])
  act(() => host.querySelector<HTMLButtonElement>('[data-plan="b-draft"] button')!.click())
  expect(compare).toHaveBeenCalledWith('b-selected', 'b-draft', 'b')
  act(() => host.querySelectorAll<HTMLButtonElement>('[data-plan="b-draft"] button')[1]!.click())
  expect(dialogs.at(-1)).toEqual({ dayId: 'b', accepted: 'b-selected' })
  act(() => root.unmount())
})
