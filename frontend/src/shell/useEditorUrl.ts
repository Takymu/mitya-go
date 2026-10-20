import { useEffect, useRef, useState, type ComponentType } from 'react'

import { tr } from '../i18n/i18n'
import type { Selection, UrlState } from '../kernel/types'
import { pageFor } from '../slots/registry'
import type { FrontendPlugin } from '../slots/types'
import { readUrlState } from '../state/url-state'
import { currentUrlState, updateUrlState } from '../state/useUrlState'

export type RestoreStep = { kind: 'day'; day: string } | { kind: 'open'; plan: string | null; selection: Selection; at: number | null }

export interface EditorUrlTarget {
  openPlan: (id: string) => Promise<void>
  focusOrder: (id: string) => void
  selectEngineer: (id: string | null) => void
  selectEngineers?: (ids: string[]) => void
  setAt: (minute: number | null) => void
}

export interface EditorUrlInput extends EditorUrlTarget {
  days: { id: string }[]
  daysReady?: boolean
  dayId: string
  setDay: (id: string) => void
  planId: string | null
  selection: Selection
  at: number | null
  onRestored?: () => void
}

export function useEditorUrl(input: EditorUrlInput): void {
  const pending = useRef<UrlState | null>(currentUrlState())
  const latest = useRef(input)
  const [restored, setRestored] = useState(false)
  latest.current = input
  const { days, daysReady = true, dayId, planId, selection, at } = input

  useEffect(() => {
    const want = pending.current
    const step = want === null ? null : restoreStep(want, days, dayId, daysReady)
    if (step === null) {
      return
    }
    if (step.kind === 'day') {
      latest.current.setDay(step.day)
      return
    }

    pending.current = null
    void applyRestore(step, latest.current).then(() => {
      setRestored(true)
      latest.current.onRestored?.()
    })
  }, [days, daysReady, dayId])

  useEffect(() => {
    if (!restored) {
      return
    }
    updateUrlState((previous) => editorUrl(previous, { dayId, planId, selection, at }))
  }, [restored, dayId, planId, selection, at])
}

export function restoreStep(url: UrlState, days: { id: string }[], dayId: string, ready = true): RestoreStep | null {
  if (!ready || days.length === 0) {
    return null
  }
  if (url.day !== null && url.day !== dayId) {
    if (days.some((day) => day.id === url.day)) {
      return { kind: 'day', day: url.day }
    }
  }

  return { kind: 'open', plan: url.plan, selection: url.selection, at: url.at }
}

export async function applyRestore(step: Extract<RestoreStep, { kind: 'open' }>, target: EditorUrlTarget): Promise<void> {
  if (step.plan !== null) {
    await target.openPlan(step.plan)
  }

  const order = step.selection.orders[0]
  const engineers = step.selection.engineers
  if (order !== undefined) {
    target.focusOrder(order)
  } else if (engineers.length > 0) {
    if (target.selectEngineers) {
      target.selectEngineers(engineers)
    } else {
      target.selectEngineer(engineers[0])
    }
  }
  target.setAt(step.at)
}

export async function planOfDay<T extends { optimized: { scenario_id: string } }>(getPlan: (id: string) => Promise<T>, id: string, dayId: string): Promise<T> {
  const response = await getPlan(id)
  if (response.optimized.scenario_id !== dayId) {
    throw new Error(tr('ui.shell.error.otherDay'))
  }

  return response
}

export function editorUrl<S extends UrlState>(previous: S, editor: { dayId: string; planId: string | null; selection: Selection; at: number | null }): S {
  return { ...previous, day: editor.dayId, plan: editor.planId, selection: editor.selection, at: editor.at }
}

export function selectionOf(order: string | null, engineers: string | readonly string[] | null): Selection {
  const list = engineers === null ? [] : typeof engineers === 'string' ? [engineers] : [...engineers]
  return { orders: order === null ? [] : [order], engineers: list }
}

export function pageFromSearch(search: string, plugins?: FrontendPlugin[]): ComponentType<{ url: UrlState }> | null {
  const page = readUrlState(search).page
  if (page === null) {
    return null
  }

  return pageFor(page, plugins)
}
