import { LoaderCircle, X } from 'lucide-react'

import { useT } from '../i18n/I18nProvider'
import { useEditor } from '../shell/editor-context'
import type { TreePlan } from './project-tree'

export function PendingPlan({ plans }: { plans: TreePlan[] }) {
  const t = useT()
  const { actions } = useEditor()
  if (plans.length === 0) {
    return null
  }
  const progress = plans.every((plan) => plan.progress != null)
    ? plans.reduce((sum, plan) => sum + plan.progress!, 0) / plans.length
    : null
  const label = t('ui.tree.plan.creating')
  const cancel = t('ui.tree.plan.cancel')

  return (
    <div className="tr-pending" role="status">
      <div className="tr-pending-head">
        <LoaderCircle className="glyph" strokeWidth="var(--line-2)" aria-hidden />
        <span className="tr-text">{label}</span>
        {progress !== null && <span className="tr-date">{t('ui.tree.plan.progress', { percent: Math.round(progress * 100) })}</span>}
        <button type="button" className="tr-act" aria-label={cancel} title={cancel} onClick={actions.cancelRun}><X className="glyph" strokeWidth="var(--line-2)" aria-hidden /></button>
      </div>
      <progress aria-label={label} max={1} value={progress ?? undefined} />
    </div>
  )
}
