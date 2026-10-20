import { CircleCheck, LoaderCircle, X } from 'lucide-react'

import { useLastCompute } from '../data/last-compute'
import { computeProgressMessage, computeRemaining } from '../data/useCompute'
import { useT } from '../i18n/I18nProvider'
import { useEditor } from '../shell/editor-context'
import { figureParts } from './PlanRow'
import { kernelSummary, type TreePlan } from './project-tree'

export function PendingPlan({ plans }: { plans: TreePlan[] }) {
  const t = useT()
  const { actions, dayId, hoverPlan, setHoverPlan, setWorkspace } = useEditor()
  const last = useLastCompute()
  const compute = last?.state === 'running' && last.dayId === dayId ? last : null
  if (plans.length === 0) {
    return null
  }
  const progress = compute?.progress ?? (plans.every((plan) => plan.progress != null)
    ? plans.reduce((sum, plan) => sum + plan.progress!, 0) / plans.length
    : 0)
  const label = compute ? t(computeProgressMessage(compute)) : t('ui.tree.plan.creating')
  const remaining = compute ? computeRemaining(compute) : null
  const previews = compute?.variants?.previews ?? []
  const cancel = t('ui.tree.plan.cancel')

  return (
    <div className="tr-pending">
      <div className="tr-pending-head">
        <LoaderCircle className="glyph is-spinning" strokeWidth="var(--line-2)" aria-hidden />
        <span className="tr-text" title={label}>{label}</span>
        <button type="button" className="tr-act" aria-label={cancel} title={cancel} onClick={actions.cancelRun}><X className="glyph" strokeWidth="var(--line-2)" aria-hidden /></button>
      </div>
      <div className="tr-pending-values">
        <span>{t('ui.tree.plan.progress', { percent: Math.min(99, Math.round(progress * 100)) })}</span>
        {remaining !== null && <span>{t('ui.shell.run.remaining', { seconds: remaining })}</span>}
      </div>
      <progress aria-label={label} max={1} value={progress} />
      <span className="tr-pending-live" role="status" aria-live="polite" aria-atomic="true">{label}{previews.length > 0 ? t('ui.tree.plan.variants-ready', { count: previews.length }) : ''}</span>
      {previews.map((preview) => {
        const summary = kernelSummary(preview.metrics)
        const figures = figureParts(t, summary, null).map((figure) => figure.text).join(' · ')
        const open = () => setHoverPlan(preview.plan.id)
        return (
          <button
            type="button"
            className="tr-pending-preview"
            key={preview.plan.id}
            aria-pressed={hoverPlan === preview.plan.id}
            title={t('ui.tree.plan.preview-open', { name: preview.name, figures })}
            onMouseEnter={open}
            onFocus={open}
            onClick={() => { open(); setWorkspace('planning') }}
          >
            <CircleCheck className="glyph" strokeWidth="var(--line-2)" aria-hidden />
            <span className="tr-plan-text">
              <span className="tr-plan-name">{preview.name}</span>
              <span className="tr-pending-figures">{figures}</span>
            </span>
          </button>
        )
      })}
    </div>
  )
}
