import { Clock3, LoaderCircle, X } from 'lucide-react'
import { useEffect, useState } from 'react'

import { useLastCompute } from '../data/last-compute'
import { computeRemaining } from '../data/useCompute'
import { useT } from '../i18n/I18nProvider'
import { useEditor } from '../shell/editor-context'
import type { TreePlan } from './project-tree'

export function PendingPlan({ plans }: { plans: TreePlan[] }) {
  const t = useT()
  const { actions, compute: activeCompute, dayId, setHoverPlan, live } = useEditor()
  const last = useLastCompute()
  const compute = last?.state === 'running' && last.dayId === dayId ? last : null
  const [activeVariant, setActiveVariant] = useState<number | null>(null)
  const activePreview = compute?.variants?.previews.find((preview) => preview.variant_index === activeVariant)
  useEffect(() => {
    if (activeVariant !== null && activePreview) {
      setHoverPlan(activePreview.plan.id)
    }
  }, [activeVariant, activePreview, setHoverPlan])
  if (plans.length === 0) {
    return null
  }
  const variants = compute?.variants
  const rows = variants?.variants?.filter((variant) => variant.state === 'queued' || variant.state === 'running')
    .map((variant) => ({
      id: String(variant.index),
      name: variant.name,
      queued: variant.state === 'queued',
      progress: variant.progress,
      remaining: Math.max(0, Math.ceil(variant.remaining_s)),
      previewId: variants.previews.find((preview) => preview.variant_index === variant.index)?.plan.id ?? null,
      cancel: () => { void activeCompute.cancel(variant.index) },
    })) ?? plans.map((plan) => ({
      id: plan.id,
      name: plan.name,
      queued: false,
      progress: plan.progress ?? compute?.progress ?? 0,
      remaining: compute ? computeRemaining(compute) : null,
      previewId: variants?.previews.at(-1)?.plan.id ?? null,
      cancel: actions.cancelRun,
    }))
  if (rows.length === 0) {
    return null
  }
  const label = t('ui.tree.plan.in-progress')
  const cancelBatch = t('ui.tree.plan.cancel-batch')

  return (
    <section className="tr-plans tr-plan-group tr-pending" aria-label={label}>
      <div className="tr-pending-head">
        <h3>{label}</h3>
        <button type="button" className="tr-act" aria-label={cancelBatch} title={cancelBatch} onClick={actions.cancelRun}>
          <X className="glyph" strokeWidth="var(--line-2)" aria-hidden />
        </button>
      </div>
      <span className="tr-pending-live" role="status" aria-live="polite" aria-atomic="true">{rows.map((row) => row.name).join(', ')}</span>
      <ul>
        {rows.map((row) => {
          const cancel = t('ui.tree.plan.cancel-variant', { name: row.name })
          const progress = Math.min(0.99, Math.max(0, row.progress))
          const hover = () => {
            setActiveVariant(variants?.variants ? Number(row.id) : null)
            setHoverPlan(row.previewId)
            live.setPeekKey(compute ? null : row.id.replace(/^run:/, ''))
          }
          const leave = () => { setActiveVariant(null); setHoverPlan(null); live.setPeekKey(null) }
          return (
            <li key={row.id} className="tr-pending-row" onMouseEnter={hover} onMouseLeave={leave} onFocus={hover} onBlur={(event) => { if (!event.currentTarget.contains(event.relatedTarget)) leave() }}>
              <button type="button" className="tr-pending-open" aria-busy={!row.queued} onClick={hover}>
                {row.queued
                  ? <Clock3 className="glyph" strokeWidth="var(--line-2)" aria-hidden />
                  : <LoaderCircle className="glyph is-spinning" strokeWidth="var(--line-2)" aria-hidden />}
                <span className="tr-plan-text">
                  <span className="tr-plan-name">{row.name}</span>
                  <span className="tr-pending-values">
                    {row.queued ? <span>{t('ui.tree.plan.queued')}</span> : <>
                      <span>{t('ui.tree.plan.progress', { percent: Math.round(progress * 100) })}</span>
                      {row.remaining !== null && <span>{t('ui.tree.plan.remaining', { seconds: row.remaining })}</span>}
                    </>}
                  </span>
                  {!row.queued && <progress aria-label={row.name} max={1} value={progress} />}
                </span>
              </button>
              <button type="button" className="tr-act" aria-label={cancel} title={cancel} onClick={row.cancel}>
                <X className="glyph" strokeWidth="var(--line-2)" aria-hidden />
              </button>
            </li>
          )
        })}
      </ul>
    </section>
  )
}
