import { useContext, useEffect, useRef, useState, type ReactNode } from 'react'

import { api, ApiError } from '../api'
import { ContextMenu } from '../shell/ContextMenu'
import { DataContext } from '../data/hooks'
import { downloadText } from '../file/project-files'
import { currentLang } from '../i18n/i18n'
import { useT } from '../i18n/I18nProvider'
import { exportPlanReport, KernelError } from '../kernel/client'
import type { PlanView } from '../kernel/types'
import { useEditor } from '../shell/editor-context'
import type { TreePlan } from './project-tree'
import { useContextTarget } from './useContextTarget'
import type { Projects } from './useProjects'
import './plan-actions.css'

type Edit = 'save' | 'copy' | 'rename' | 'delete'

export function PlanActions({ plan, data, dayId, baseline, accepted = null, children }: { plan: TreePlan; data: Projects; dayId: string; baseline: TreePlan | null; accepted?: TreePlan | null; children: ReactNode }) {
  const t = useT()
  const editor = useEditor()
  const store = useContext(DataContext)
  const context = useContextTarget()
  const [edit, setEdit] = useState<Edit | null>(null)
  const returnFocus = useRef<HTMLElement | null>(null)
  const startEdit = (kind: Edit) => {
    returnFocus.current = context.target?.returnFocus ?? null
    setEdit(kind)
  }
  const [message, setMessage] = useState<string | null>(null)
  const disabled = editor.busy || editor.review !== null || plan.running
  const kernel = data.kernelDays.has(dayId) && plan.kind === 'plan'
  const comparable = !plan.running
  const comparisonPlanId = async () => plan.kind === 'saved' ? (await api.previewSaved(plan.id.slice('saved:'.length))).optimized.id : plan.id
  const compareBase = () => {
    if (baseline === null || plan.id === baseline.id) {
      return
    }
    void comparisonPlanId()
      .then((id) => editor.actions.compare(baseline.id, id, dayId))
      .catch(() => setMessage(t('ui.tree.plan.action-failed')))
  }
  const perform = async (kind: Edit, name: string) => {
    const action = kind === 'copy' ? 'save' : kind
    if (kernel) {
      const view = await store.transport.query<PlanView>('kernel.plan', { day_id: dayId, plan_id: plan.id })
      await store.transport.command({ name: `kernel.${action}`, day_id: dayId, plan_id: plan.id, expected_version: view.plan?.version, args: action === 'delete' ? {} : { name } })
      store.invalidate()
      if (action === 'delete' && plan.id === data.currentPlanId) {
        const next = data.projects.find((project) => project.id === dayId)?.plans.find((item) => item.id !== plan.id && !item.running)
        if (next) {
          data.open(next)
        } else {
          editor.setDay(dayId)
        }
      }
    } else if (action === 'save' && plan.kind === 'saved') {
      await api.copySaved(plan.id.slice('saved:'.length), name)
    } else if (action === 'save') {
      await api.savePlan(plan.id, name)
    } else if (action === 'rename' && plan.kind === 'saved') {
      await api.renameSaved(plan.id.slice('saved:'.length), name)
    } else if (action === 'delete' && plan.kind === 'saved') {
      await api.deleteSaved(plan.id.slice('saved:'.length))
    } else if (action === 'rename') {
      await api.renamePlan(plan.id, name)
      if (data.currentPlanId) {
        await editor.actions.openPlan(data.currentPlanId)
      }
    } else if (action === 'delete') {
      await api.deletePlan(plan.id)
      if (data.currentPlanId && data.currentPlanId !== plan.id) {
        await editor.actions.openPlan(data.currentPlanId)
      }
    }
    data.refreshSaved()
    setMessage(t(`ui.tree.plan.${action === 'delete' ? 'deleted' : action === 'rename' ? 'renamed' : 'saved'}`))
    setEdit(null)
  }
  const compareAccepted = () => {
    if (accepted === null) {
      return
    }
    void comparisonPlanId()
      .then((id) => editor.actions.compare(accepted.id, id, dayId))
      .catch(() => setMessage(t('ui.tree.plan.action-failed')))
  }
  const exportPlan = () => {
    if (kernel) {
      void exportPlanReport(dayId, plan.id, currentLang())
        .then((report) => downloadText(`${plan.name}.json`, report, 'application/json;charset=utf-8'))
        .catch(() => setMessage(t('ui.tree.plan.action-failed')))
      return
    }
    const url = plan.kind === 'saved' ? api.savedExportUrl(plan.id.slice('saved:'.length)) : api.exportUrl(plan.id)
    window.open(url, '_blank', 'noreferrer')
  }

  return (
    <li className="tr-plan-context" onContextMenu={context.onContextMenu} onKeyDown={context.onKeyDown}>
      {children}
      {message && <span className="tr-action-status" role="status">{message}</span>}
      {context.target && (
        <ContextMenu label={plan.name} {...context.target} onClose={context.close}>
          {plan.id === data.currentPlanId
            ? <button type="button" role="menuitem" disabled={disabled} onClick={editor.actions.closePlan}>{t('ui.file.close-plan')}</button>
            : <button type="button" role="menuitem" disabled={disabled} onClick={() => data.open(plan)}>{t('ui.tree.plan.open')}</button>}
          <button type="button" role="menuitem" disabled={disabled || !comparable || accepted === null || accepted.id === plan.id} onClick={compareAccepted}>{t('ui.tree.plan.compare')}</button>
          <button type="button" role="menuitem" disabled={disabled || !comparable || baseline === null || baseline.id === plan.id} onClick={compareBase}>{t('ui.tree.plan.compare-base')}</button>
          <button type="button" role="menuitem" disabled={disabled || plan.kind === 'baseline'} onClick={() => { void perform('save', plan.name).catch(() => setMessage(t('ui.tree.plan.action-failed'))) }}>{t('ui.tree.plan.save')}</button>
          <button type="button" role="menuitem" disabled={disabled || plan.kind === 'baseline'} onClick={() => startEdit('copy')}>{t('ui.tree.plan.copy')}</button>
          <button type="button" role="menuitem" disabled={disabled || plan.kind === 'baseline'} onClick={exportPlan}>{t('ui.tree.plan.export')}</button>
          <button type="button" role="menuitem" disabled={disabled || plan.kind === 'baseline'} onClick={() => startEdit('rename')}>{t('ui.tree.plan.rename')}</button>
          <button type="button" role="menuitem" className="tr-destructive" disabled={disabled || plan.kind === 'baseline'} onClick={() => startEdit('delete')}>{t('ui.tree.plan.delete')}</button>
        </ContextMenu>
      )}
      {edit && <PlanActionDialog kind={edit} name={plan.name} returnFocus={returnFocus.current} onClose={() => setEdit(null)} onSubmit={(name) => perform(edit, name)} />}
    </li>
  )
}

function PlanActionDialog({ kind, name, returnFocus, onClose, onSubmit }: { kind: Edit; name: string; returnFocus: HTMLElement | null; onClose: () => void; onSubmit: (name: string) => Promise<void> }) {
  const t = useT()
  const dialog = useRef<HTMLDialogElement>(null)
  const [value, setValue] = useState(name)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  useEffect(() => {
    dialog.current?.showModal()
    return () => returnFocus?.focus()
  }, [returnFocus])

  return (
    <dialog ref={dialog} className="tr-dialog tr-action-dialog" aria-label={t(`ui.tree.plan.${kind}`)} onCancel={onClose} onClose={onClose}>
      <form className="tr-dialog-body" onSubmit={(event) => {
        event.preventDefault()
        setPending(true)
        setError(null)
        void onSubmit(value.trim()).catch((failure: unknown) => { setError(failure instanceof KernelError && failure.reasons[0] ? t(failure.reasons[0]) : failure instanceof ApiError ? failure.message : t('ui.tree.plan.action-failed')); setPending(false) })
      }}>
        <h2>{t(`ui.tree.plan.${kind}`)}</h2>
        {kind === 'delete' ? <p>{t('ui.tree.plan.delete-confirm', { name })}</p> : <input autoFocus className="tr-search" aria-label={t('ui.tree.plan.name')} value={value} maxLength={80} onFocus={(event) => event.currentTarget.select()} onChange={(event) => setValue(event.target.value)} />}
        {error && <p role="alert">{error}</p>}
        <div className="tr-action-buttons">
          <button type="button" autoFocus={kind === 'delete'} disabled={pending} onClick={onClose}>{t('ui.common.cancel')}</button>
          <button type="submit" className={kind === 'delete' ? 'tr-destructive' : 'primary'} disabled={pending || (kind !== 'delete' && value.trim() === '')}>{t(`ui.tree.plan.${kind === 'save' || kind === 'copy' ? 'save-confirm' : kind}`)}</button>
        </div>
      </form>
    </dialog>
  )
}
