import { useEffect, useId, useRef, useState } from 'react'

import { ApiError } from '../api'
import { useKernelPlan } from '../data/hooks'
import { currentLang } from '../i18n/i18n'
import { formatKm, formatNumber } from '../i18n/format'
import { useT } from '../i18n/I18nProvider'
import { KernelError } from '../kernel/client'
import { kernelSummary, type PlanSummary, type TreePlan } from './project-tree'

interface PlanAcceptanceDialogProps {
  plan: TreePlan
  accepted: TreePlan | null
  dayId: string
  returnFocus: HTMLElement | null
  onAccept: (id: string) => Promise<boolean>
  onClose: () => void
}

export function PlanAcceptanceDialog({ plan, accepted, dayId, returnFocus, onAccept, onClose }: PlanAcceptanceDialogProps) {
  const t = useT()
  const id = useId()
  const dialog = useRef<HTMLDialogElement>(null)
  const cancel = useRef<HTMLButtonElement>(null)
  const confirm = useRef<HTMLButtonElement>(null)
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(null)
  const needsTotal = plan.summary?.total == null
  const view = useKernelPlan(needsTotal ? dayId : null, plan.id)
  const needsAccepted = accepted !== null && accepted.summary === null
  const acceptedView = useKernelPlan(needsAccepted ? dayId : null, accepted?.id ?? null)
  const acceptedMetrics = accepted?.summary ?? kernelSummary(acceptedView.data?.metrics ?? [])
  const metrics = plan.summary ?? kernelSummary(view.data?.metrics ?? [])
  const summary = metrics === null ? null : { ...metrics, total: metrics.total ?? view.data?.orders.length ?? null }
  const loading = (needsTotal && view.state === 'loading') || (needsAccepted && acceptedView.state === 'loading')
  const unavailable = summary === null || summary.total === null || (accepted !== null && acceptedMetrics === null)
  const rows: { key: keyof PlanSummary; label: string; value: string }[] = summary === null ? [] : [
    { key: 'emergencies', label: t('ui.tree.accept.emergencies'), value: summary.emergencies === null ? t('ui.tree.accept.unavailable') : summary.emergencyTotal === null ? formatNumber(summary.emergencies) : `${summary.emergencies}/${summary.emergencyTotal}` },
    { key: 'placed', label: t('ui.tree.accept.orders'), value: summary.placed === null ? t('ui.tree.accept.unavailable') : summary.total === null ? formatNumber(summary.placed) : `${summary.placed}/${summary.total}` },
    { key: 'engineers', label: t('ui.tree.accept.engineers'), value: summary.engineers === null ? t('ui.tree.accept.unavailable') : formatNumber(summary.engineers) },
    { key: 'km', label: t('ui.tree.accept.distance'), value: summary.km === null ? t('ui.tree.accept.unavailable') : formatKm(summary.km) },
  ]

  useEffect(() => {
    dialog.current?.showModal()
    cancel.current?.focus()
    return () => {
      const target = returnFocus?.isConnected ? returnFocus : document.getElementById(`tr-plan-open-${plan.id}`)
      target?.focus()
    }
  }, [returnFocus, plan.id])

  useEffect(() => {
    if (error !== null) {
      confirm.current?.focus()
    }
  }, [error])

  const submit = async () => {
    if (pending || loading || unavailable) {
      return
    }
    setPending(true)
    setError(null)
    try {
      if (await onAccept(plan.id)) {
        onClose()
        return
      }
      setError(t('ui.tree.accept.failed'))
    } catch (failure) {
      setError(failure instanceof KernelError && failure.reasons[0] ? t(failure.reasons[0]) : failure instanceof ApiError ? failure.message : t('ui.tree.accept.failed'))
    }
    setPending(false)
  }

  return (
    <dialog ref={dialog} className="tr-dialog tr-accept-dialog" aria-labelledby={`${id}-title`} aria-describedby={`${id}-name`} onCancel={(event) => { event.preventDefault(); if (!pending) { onClose() } }}>
      <form className="tr-dialog-body" aria-busy={pending || loading} onSubmit={(event) => { event.preventDefault(); void submit() }}>
        <h2 id={`${id}-title`}>{t('ui.tree.accept.title')}</h2>
        <p className="tr-accept-name" id={`${id}-name`}>{plan.name}</p>
        {accepted && <p className="tr-accept-comparison">{t('ui.tree.accept.comparison', { name: accepted.name })}</p>}
        <table className="tr-accept-summary">
          <thead><tr><th scope="col">{t('ui.tree.accept.metric')}</th><th scope="col">{t('ui.tree.accept.plan')}</th>{accepted && <th scope="col">{t('ui.tree.accept.change')}</th>}</tr></thead>
          <tbody>{rows.map(({ key, label, value }) => (
            <tr key={key}><th scope="row">{label}</th><td>{value}</td>{accepted && <td>{difference(summary?.[key] ?? null, acceptedMetrics?.[key] ?? null, key === 'km') ?? t('ui.tree.accept.unavailable')}</td>}</tr>
          ))}</tbody>
        </table>
        {loading && <p role="status">{t('ui.tree.accept.loading')}</p>}
        {!loading && unavailable && <p role="alert">{t('ui.tree.accept.load-failed')}</p>}
        {error && <p role="alert">{error}</p>}
        <div className="tr-action-buttons">
          <button ref={cancel} type="button" disabled={pending} onClick={onClose}>{t('ui.common.cancel')}</button>
          <button ref={confirm} type="submit" className="primary" disabled={pending || loading || unavailable}>{t('ui.tree.accept.confirm')}</button>
        </div>
      </form>
    </dialog>
  )
}

function difference(value: number | null, previous: number | null, distance: boolean): string | null {
  if (value === null || previous === null) {
    return null
  }
  return new Intl.NumberFormat(currentLang(), { signDisplay: 'exceptZero', maximumFractionDigits: distance ? 1 : 0, ...(distance ? { style: 'unit', unit: 'kilometer' } : {}) }).format(value - previous)
}
