import { useEffect, useId, useRef, useState } from 'react'

import { useKernelPlan } from '../data/hooks'
import { RECOMPUTE_MODES, type RecomputeMode } from '../data/useKernelPlanning'
import { useT } from '../i18n/I18nProvider'
import type { Plan } from '../kernel/types'
import type { TreePlan } from './project-tree'

interface PlanRecomputeDialogProps {
  plan: TreePlan
  dayId: string
  returnFocus: HTMLElement | null
  onRecompute: (source: Plan, mode: RecomputeMode) => Promise<boolean>
  onClose: () => void
}

export function PlanRecomputeDialog({ plan, dayId, returnFocus, onRecompute, onClose }: PlanRecomputeDialogProps) {
  const t = useT()
  const id = useId()
  const dialog = useRef<HTMLDialogElement>(null)
  const first = useRef<HTMLInputElement>(null)
  const [mode, setMode] = useState<RecomputeMode>('minimal')
  const [pending, setPending] = useState(false)
  const [failed, setFailed] = useState(false)
  const confirm = useRef<HTMLButtonElement>(null)
  const source = useKernelPlan(dayId, plan.id)
  const ready = source.state === 'ready' && source.data?.plan?.id === plan.id

  useEffect(() => {
    dialog.current?.showModal()
    first.current?.focus()
    return () => {
      const target = returnFocus?.isConnected ? returnFocus : document.getElementById(`tr-plan-open-${plan.id}`)
      target?.focus()
    }
  }, [returnFocus, plan.id])

  useEffect(() => {
    if (failed && !pending) {
      confirm.current?.focus()
    }
  }, [failed, pending])

  const submit = async () => {
    if (pending || !ready || !source.data?.plan) {
      return
    }
    setPending(true)
    setFailed(false)
    const started = await onRecompute(source.data.plan, mode).catch(() => false)
    if (started) {
      onClose()
      return
    }
    setPending(false)
    setFailed(true)
  }

  return (
    <dialog ref={dialog} className="tr-dialog tr-recompute-dialog" aria-labelledby={`${id}-title`} aria-describedby={`${id}-name`} onCancel={(event) => { event.preventDefault(); if (!pending) { onClose() } }}>
      <form className="tr-dialog-body" aria-busy={pending} onSubmit={(event) => { event.preventDefault(); void submit() }}>
        <h2 id={`${id}-title`}>{t('ui.tree.plan.recompute')}</h2>
        <p className="tr-accept-name" id={`${id}-name`}>{plan.name}</p>
        <fieldset className="tr-recompute-modes" disabled={pending}>
          <legend>{t('ui.tree.recompute.changes')}</legend>
          {RECOMPUTE_MODES.map((value, index) => (
            <label key={value}>
              <input ref={index === 0 ? first : undefined} type="radio" name={`${id}-mode`} value={value} checked={mode === value} onChange={() => setMode(value)} />
              {t(`ui.tree.recompute.${value}`)}
            </label>
          ))}
        </fieldset>
        {source.state === 'error' && <p role="alert">{t(source.error ?? 'ui.tree.recompute.failed')}</p>}
        {failed && <p role="alert">{t('ui.tree.recompute.failed')}</p>}
        <div className="tr-action-buttons">
          <button type="button" disabled={pending} onClick={onClose}>{t('ui.common.cancel')}</button>
          <button ref={confirm} type="submit" className="primary" disabled={!ready || pending} aria-busy={source.state === 'loading'}>{t('ui.tree.plan.recompute')}</button>
        </div>
      </form>
    </dialog>
  )
}
