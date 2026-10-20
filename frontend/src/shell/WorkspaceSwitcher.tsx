import { useEffect } from 'react'

import { planOptions, shownPair } from '../analysis/PlanPicker'
import { sideOf, sourceOf } from '../analysis/compare/sides'
import { shortVerdictText, verdictText } from '../analysis/verdict'
import { useCommand } from '../commands/registry'
import { usePlanTree } from '../data/hooks'
import { useDayMode, type DayMode } from '../day/day-mode'
import { comparePair } from '../derive'
import { useT } from '../i18n/I18nProvider'
import type { Translator } from '../i18n/i18n'
import { hhmm } from '../time'
import { BASELINE } from '../useComparedPlans'
import { useEditor, WORKSPACES, type EditorContextValue, type Workspace } from './editor-context'

const HOTKEYS: Record<Workspace, string> = { planning: 'Digit1', day: 'Digit2', analysis: 'Digit3' }

export function WorkspaceSwitcher() {
  const editor = useEditor()
  const t = useT()
  const tree = usePlanTree()
  const currentId = editor.plan?.id ?? (editor.analysisPair?.b === BASELINE ? editor.analysisPair.a : editor.analysisPair?.b) ?? null
  const proposal = editor.review ? { plan: editor.review.record.after, scenario: editor.review.scenario } : null
  const pair = currentId === null ? null : shownPair(editor.analysisPair, currentId, proposal?.plan.id ?? null)
  const loadA = pair && currentId ? sourceOf(pair.a, currentId, proposal) : null
  const loadB = pair && currentId ? sourceOf(pair.b, currentId, proposal) : null
  const compared = editor.compared

  useEffect(() => {
    if (!compared || editor.workspace !== 'analysis') {
      return
    }
    for (const id of [loadA, loadB]) {
      if (id !== null && compared.byId[id] === undefined) {
        compared.request(id)
      }
    }
  }, [loadA, loadB, compared?.byId, compared?.request, editor.workspace])

  const planNames = Object.fromEntries(tree.data?.folders.flatMap((folder) => folder.days.flatMap((day) => day.plans.map(({ plan }) => [plan.id, plan.name]))) ?? [])

  return (
    <nav className="sh-workspaces" aria-label={t('ui.shell.workspaces')}>
      {WORKSPACES.map((workspace) => (
        <WorkspaceTab key={workspace} workspace={workspace} editor={editor} t={t} planNames={planNames} />
      ))}
    </nav>
  )
}

function WorkspaceTab({ workspace, editor, t, planNames }: { workspace: Workspace; editor: EditorContextValue; t: Translator; planNames: Record<string, string> }) {
  const mode = useDayMode(editor.kernel)
  const title = t(`ui.shell.workspace.${workspace}`)
  const enabled = workspace !== 'analysis' || editor.plan !== null || editor.analysisPair?.b != null
  const active = editor.workspace === workspace
  const status = workspaceStatus(workspace, editor, t, editor.kernelDay ? mode : 'simulation', planNames)
  useCommand({ id: `workspace.${workspace}`, title, hotkey: HOTKEYS[workspace], enabled, run: () => editor.setWorkspace(workspace) })

  return (
    <button
      type="button"
      aria-current={active ? 'page' : undefined}
      className={active ? 'sh-ws on' : 'sh-ws'}
      disabled={!enabled}
      title={status.detail ? `${title}: ${status.detail}` : `${title} (${WORKSPACES.indexOf(workspace) + 1})`}
      aria-label={status.detail ? `${title}: ${status.detail}` : undefined}
      onClick={() => editor.setWorkspace(workspace)}
    >
      <span className="sh-ws-name">{title}</span>
      <span className={status.alert ? 'sh-ws-status alert' : 'sh-ws-status'} role={status.alert ? 'status' : undefined} aria-hidden={status.detail || !status.text ? true : undefined} style={workspace === 'analysis' ? { color: 'var(--muted)' } : undefined}>
        {status.text}
      </span>
    </button>
  )
}

export function workspaceStatus(workspace: Workspace, editor: Pick<EditorContextValue, 'plan' | 'review' | 'sim' | 'simTouched'> & Partial<Pick<EditorContextValue, 'analysisPair' | 'compared' | 'variants' | 'mine' | 'workspace'>>, t: Translator, mode: DayMode = 'simulation', planNames: Record<string, string> = {}): { text: string; alert: boolean; detail?: string } {
  if (workspace === 'planning' && editor.plan !== null) {
    const { assigned, orders_total } = editor.plan.metrics
    return { text: t('ui.shell.status.assigned', { assigned, total: orders_total }), alert: false }
  }
  if (workspace === 'day' && editor.review !== null) {
    return { text: t('ui.shell.status.decision'), alert: true }
  }
  if (workspace === 'day' && mode === 'execution') {
    return { text: t('ui.day.mode.execution'), alert: false }
  }
  if (workspace === 'day') {
    const time = hhmm(Math.floor(editor.sim.clock))
    const state = editor.sim.clock >= editor.sim.range[1] ? 'finished' : editor.sim.playing ? 'running' : editor.simTouched ? 'paused' : 'unstarted'
    return { text: t(`ui.shell.status.${state}`, { time }), alert: false }
  }
  if (workspace === 'analysis') {
    const currentId = editor.plan?.id ?? (editor.analysisPair?.b === BASELINE ? editor.analysisPair.a : editor.analysisPair?.b) ?? null
    const plan = editor.plan ?? (currentId === null ? null : editor.compared?.byId[currentId]?.optimized ?? null)
    if (plan === null || currentId === null || editor.analysisPair === undefined || editor.compared === undefined) {
      return { text: t('ui.shell.status.selectB'), alert: false }
    }
    const proposal = editor.review ? { plan: editor.review.record.after, scenario: editor.review.scenario } : null
    const pair = shownPair(editor.analysisPair, currentId, proposal?.plan.id ?? null)
    const a = sideOf(pair.a, currentId, proposal, editor.compared.byId)
    const b = sideOf(pair.b, currentId, proposal, editor.compared.byId)
    if (a === null || b === null) {
      const loading = [pair.a, pair.b].some((id) => {
        const source = sourceOf(id, currentId, proposal)
        return source !== null && editor.compared?.byId[source] === undefined
      })
      return { text: loading && editor.workspace !== 'analysis' ? '' : t(loading ? 'ui.analysis.loading' : 'ui.shell.status.selectB'), alert: false }
    }
    const comparison = comparePair(a.plan.metrics, b.plan.metrics)
    const options = planOptions(t, { plan, variants: editor.variants ?? [], mine: editor.mine ?? null, proposal: proposal?.plan ?? null }, pair)
    const baselineId = editor.compared.byId[currentId]?.baseline?.id
    const nameOf = (id: string) => {
      const planId = id === BASELINE ? baselineId : id
      return (planId && planNames[planId]) || options.find((option) => option.id === id)?.title || id
    }
    const detail = t('ui.shell.status.comparison', { verdict: verdictText(t, comparison), planA: nameOf(pair.a), planB: nameOf(pair.b) })
    return { text: shortVerdictText(t, comparison), alert: false, detail }
  }

  return { text: '', alert: false }
}
