import { describe, expect, it, vi } from 'vitest'

import { applyRestore, editorUrl, pageFromSearch, planOfDay, restoreStep, selectionOf } from '../src/shell/useEditorUrl'
import type { FrontendPlugin } from '../src/slots/types'
import { readUrlState, writeUrlState } from '../src/state/url-state'

const DAYS = [{ id: 'demo' }, { id: 'vostok' }]

function fakeEditor(plans: Record<string, string>) {
  const editor = {
    dayId: 'demo',
    planId: null as string | null,
    order: null as string | null,
    engineer: null as string | null,
    engineers: [] as string[],
    at: null as number | null,
  }
  const getPlan = vi.fn(async (id: string) => {
    if (!plans[id]) {
      throw new Error('404')
    }
    return { optimized: { scenario_id: plans[id] } }
  })
  const target = {
    openPlan: async (id: string) => {
      try {
        await planOfDay(getPlan, id, editor.dayId)
        editor.planId = id
      } catch {
        editor.planId = null
      }
    },
    focusOrder: (id: string) => {
      editor.order = id
    },
    selectEngineer: (id: string | null) => {
      editor.engineer = id
      editor.engineers = id === null ? [] : [id]
    },
    selectEngineers: (ids: string[]) => {
      editor.engineers = ids
      editor.engineer = ids[0] ?? null
    },
    setAt: (minute: number | null) => {
      editor.at = minute
    },
  }
  return { editor, target, getPlan }
}

async function openLink(search: string, plans: Record<string, string>) {
  const url = readUrlState(search)
  const { editor, target, getPlan } = fakeEditor(plans)

  expect(restoreStep(url, [], editor.dayId)).toBeNull()
  let step = restoreStep(url, DAYS, editor.dayId)
  if (step?.kind === 'day') {
    editor.dayId = step.day
    step = restoreStep(url, DAYS, editor.dayId)
  }
  if (step?.kind !== 'open') {
    throw new Error('restore must end with opening the plan')
  }
  await applyRestore(step, target)

  return { editor, getPlan }
}

describe('editor link', () => {
  it('waits for the catalog before opening a link for the default day', () => {
    const url = readUrlState('?day=demo&plan=p0007&orders=V-046&at=847')

    expect(restoreStep(url, [{ id: 'demo' }], 'demo', false)).toBeNull()
    expect(restoreStep(url, DAYS, 'demo', true)).toMatchObject({ kind: 'open', plan: 'p0007', at: 847 })
  })

  it('restores day, plan, selection and time', async () => {
    const { editor, getPlan } = await openLink('?day=vostok&plan=p0042&orders=V-017&at=607', { p0042: 'vostok' })

    expect(editor).toEqual({ dayId: 'vostok', planId: 'p0042', order: 'V-017', engineer: null, engineers: [], at: 607 })
    expect(getPlan).toHaveBeenCalledWith('p0042')
  })

  it('restores a selected engineer when no order is chosen', async () => {
    const { editor } = await openLink('?plan=p1&engineers=E03', { p1: 'demo' })

    expect(editor).toMatchObject({ dayId: 'demo', planId: 'p1', engineer: 'E03', engineers: ['E03'], order: null, at: null })
  })

  it('restores every selected engineer from the link', async () => {
    const { editor } = await openLink('?plan=p1&engineers=E03,E07&at=600', { p1: 'demo' })

    expect(editor).toMatchObject({ dayId: 'demo', planId: 'p1', engineers: ['E03', 'E07'], order: null, at: 600 })
  })

  it('keeps the current day when the link names an unknown one', async () => {
    const { editor, getPlan } = await openLink('?day=mars&at=600', {})

    expect(editor).toMatchObject({ dayId: 'demo', planId: null, at: 600 })
    expect(getPlan).not.toHaveBeenCalled()
  })

  it('refuses a plan that belongs to another day', async () => {
    const mismatched = await openLink('?day=vostok&plan=p1&orders=V-2', { p1: 'demo' })
    const dayless = await openLink('?plan=p9', { p9: 'vostok' })

    expect(mismatched.editor).toMatchObject({ dayId: 'vostok', planId: null, order: 'V-2' })
    expect(dayless.editor).toMatchObject({ dayId: 'demo', planId: null })
  })

  it('writes the same state back into the link', () => {
    const state = editorUrl(readUrlState('?page=x.y&keep=1'), { dayId: 'vostok', planId: 'p7', selection: selectionOf('V-1', null), at: 615 })
    const written = writeUrlState(state, '?keep=1')

    expect(written).toBe('?day=vostok&plan=p7&orders=V-1&at=615&page=x.y&keep=1')
    expect(readUrlState(written)).toMatchObject({ day: 'vostok', plan: 'p7', selection: { orders: ['V-1'], engineers: [] }, at: 615 })
  })
})

describe('page in the link', () => {
  const Page = () => null
  const plugins: FrontendPlugin[] = [{ id: 'engineer-app', pages: { day: Page } }]

  it('draws the editor for an unknown plugin page', () => {
    expect(pageFromSearch('?page=nobody.day', plugins)).toBeNull()
    expect(pageFromSearch('?page=engineer-app.week', plugins)).toBeNull()
    expect(pageFromSearch('?day=demo', plugins)).toBeNull()
  })

  it('draws a known plugin page without the editor', () => {
    expect(pageFromSearch('?page=engineer-app.day', plugins)).toBe(Page)
  })
})
