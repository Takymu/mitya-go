// @vitest-environment jsdom
import { act } from 'react'
import { createRoot } from 'react-dom/client'
import { expect, it, vi } from 'vitest'

import type { EditorContextValue } from '../shell/editor-context'
import type { TreePlan } from './project-tree'
import { useProjects, type Projects } from './useProjects'

const { openPlan, requestVariant, listSaved } = vi.hoisted(() => ({
  openPlan: vi.fn(async () => {}),
  requestVariant: vi.fn(),
  listSaved: vi.fn(async () => []),
}))
vi.mock('../shell/editor-context', () => ({ useEditor: () => ({
  dayId: 'legacy-day', plan: { id: 'active', metrics: { urgent_total: 0, urgent_assigned: 0, assigned: 0, orders_total: 0, engineers_used: 0, distance_total_km: 0 } }, days: [], variants: [], mine: null, job: null,
  actions: { openPlan, requestVariant, listSaved, closePlan: vi.fn() },
  live: { setPeekKey: vi.fn() }, setHoverPlan: vi.fn(),
}) as unknown as EditorContextValue }))
vi.mock('../data/hooks', () => ({ usePlanTree: () => ({ state: 'ready', data: { folders: [] } }) }))
vi.mock('../data/last-compute', () => ({ useLastCompute: () => null }))
vi.mock('../i18n/I18nProvider', () => ({ useT: () => (key: string) => key }))

Object.assign(globalThis, { IS_REACT_ACT_ENVIRONMENT: true })

it('selects a legacy variant through the guarded execution path', async () => {
  const host = document.createElement('div')
  const root = createRoot(host)
  let projects: Projects
  function Consumer() {
    projects = useProjects()
    return null
  }
  await act(async () => root.render(<Consumer />))
  const variant: TreePlan = { id: 'other', name: 'Вариант', status: 'draft', baseline: false, running: false, summary: null, engine: null, kind: 'plan' }
  act(() => projects!.open(variant))
  expect(requestVariant).toHaveBeenCalledWith('other')
  expect(openPlan).not.toHaveBeenCalled()
  act(() => root.unmount())
})
