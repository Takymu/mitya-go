import { Fragment, type FocusEvent } from 'react'
import { ArrowLeftRight, Check, Circle, CircleCheck, Play } from 'lucide-react'

import { cx } from '../classes'
import { useLastCompute } from '../data/last-compute'
import type { Translator } from '../i18n/i18n'
import { formatKm } from '../i18n/format'
import { useT } from '../i18n/I18nProvider'
import type { PlanStatus, PlanSummary, TreePlan } from './project-tree'

export interface Figure {
  text: string
  warn: boolean
}

interface PlanRowProps {
  plan: TreePlan
  current: boolean
  locked: boolean
  openTotal: number | null
  onOpen: () => void
  onHover: (plan: TreePlan | null) => void
  onCompare: (() => void) | null
  onSelect: (() => void) | null
}

export function PlanRow({ plan, current, locked, openTotal, onOpen, onHover, onCompare, onSelect }: PlanRowProps) {
  const t = useT()
  const compute = useLastCompute()
  const status = plan.running ? t('ui.tree.status.running') : t(`ui.tree.status.${plan.status}`)
  const summary = summaryText(t, plan)
  const compareLabel = t('ui.tree.plan.compare')
  const compareHint = t('ui.tree.plan.compare-accepted')
  const selectLabel = t('ui.tree.plan.select')
  const figures = figureParts(t, plan.summary, openTotal)
  const notes = plan.notes ?? []
  const notesId = notes.length > 0 ? `tr-notes-${plan.id}` : undefined
  const progress = plan.progress ?? (plan.running && compute?.state === 'running' ? compute.progress : null)
  const percent = progress === null || progress === undefined ? null : Math.round(progress * 100)
  const leave = (event: FocusEvent<HTMLDivElement>) => {
    if (!event.currentTarget.contains(event.relatedTarget)) {
      onHover(null)
    }
  }

  return (
    <div
      className={cx('tr-plan', current && 'is-current', plan.running && 'is-running')}
      onMouseEnter={() => onHover(plan)}
      onMouseLeave={() => onHover(null)}
      onFocus={() => onHover(plan)}
      onBlur={leave}
    >
      <button
        type="button"
        className="tr-plan-open"
        id={`tr-plan-open-${plan.id}`}
        aria-current={current ? 'true' : undefined}
        aria-busy={plan.running || undefined}
        aria-description={summary ? `${status} · ${summary}` : status}
        aria-describedby={notesId}
        title={summary ? `${plan.name}\n${status} · ${summary}` : `${plan.name}\n${status}`}
        disabled={locked && !plan.running}
        onClick={onOpen}
      >
        <StatusMark status={plan.status} running={plan.running} label={status} />
        <span className="tr-plan-text">
          <span className="tr-plan-title">
            <span className="tr-plan-name">{plan.name}</span>
          </span>
          {(plan.baseline || plan.recommended || percent !== null || notes.length > 0) && (
            <span className="tr-plan-meta">
              {plan.baseline && <span className="tr-badge">{t('ui.tree.plan.baseline')}</span>}
              {plan.recommended && <span className="tr-badge tr-recommended">{t('ui.tree.plan.recommended')}</span>}
              {percent !== null && <span className="tr-plan-percent">{t('ui.tree.plan.progress', { percent })}</span>}
              {notes.length > 0 && <span className="tr-badge tr-notes-mark">{t('ui.tree.plan.notes', { count: notes.length })}</span>}
            </span>
          )}
          <span className="tr-plan-figures">
            {figures.map((figure, index) => (
              <Fragment key={index}>
                {index > 0 && ' · '}
                <span className={cx(figure.warn && 'is-warn')}>{figure.text}</span>
              </Fragment>
            ))}
          </span>
        </span>
      </button>
      {notes.length > 0 && (
        <span className="tr-plan-notes" id={notesId} role="tooltip" tabIndex={0}>
          {notes.map((note, index) => (
            <span key={`${note.key}-${index}`} className="tr-note">
              {t(note)}
            </span>
          ))}
        </span>
      )}
      <span className="tr-plan-actions">
        <button type="button" className="tr-act" aria-label={compareLabel} title={compareHint} disabled={locked || onCompare === null} onClick={onCompare ?? undefined}>
          <ArrowLeftRight className="glyph" aria-hidden="true" />
        </button>
        {onSelect ? (
          <button type="button" className="tr-act" aria-label={selectLabel} title={selectLabel} disabled={locked} onClick={onSelect}>
            <Check className="glyph" aria-hidden="true" />
          </button>
        ) : <span className="tr-action-slot" aria-hidden="true" />}
      </span>
    </div>
  )
}

export function summaryText(t: Translator, plan: TreePlan): string {
  const summary = plan.summary
  const parts: string[] = []
  if (summary?.emergencies != null) {
    parts.push(t('ui.tree.summary.emergencies', { count: summary.emergencies }))
  }
  if (summary?.placed != null) {
    const key = summary.total === null ? 'ui.tree.summary.placed' : 'ui.tree.summary.placed-total'
    parts.push(t(key, { placed: summary.placed, total: summary.total ?? 0 }))
  }
  if (summary?.engineers != null) {
    parts.push(t('ui.tree.summary.engineers', { count: summary.engineers }))
  }
  if (summary?.km != null) {
    parts.push(formatKm(summary.km, 0))
  }
  if (plan.engine) {
    parts.push(t('ui.tree.summary.engine', { engine: plan.engine }))
  }

  return parts.join(' · ')
}

export function figureParts(t: Translator, summary: PlanSummary | null, openTotal: number | null): Figure[] {
  if (summary === null || summary.placed === null) {
    return []
  }
  const figures: Figure[] = []
  const { emergencies, emergencyTotal, placed, total, engineers, km } = summary
  if (emergencyTotal !== null && emergencyTotal > 0) {
    const done = emergencies ?? 0
    figures.push({ text: t('ui.tree.plan.figure.emergencies', { placed: done, total: emergencyTotal }), warn: done < emergencyTotal })
  } else if (emergencies !== null) {
    figures.push({ text: t('ui.tree.plan.figure.emergency-count', { count: emergencies }), warn: false })
  }
  if (total === null) {
    figures.push({ text: String(placed), warn: false })
  } else {
    figures.push({ text: t('ui.tree.plan.figures', { placed, total }), warn: openTotal !== null && total !== openTotal })
  }
  if (engineers !== null) {
    figures.push({ text: t('ui.tree.plan.figure.engineers', { count: engineers }), warn: false })
  }
  if (km !== null) {
    figures.push({ text: formatKm(km, 0), warn: false })
  }

  return figures
}

function StatusMark({ status, running, label }: { status: PlanStatus; running: boolean; label: string }) {
  if (running) {
    return <span className="tr-status spinner" role="img" aria-label={label} />
  }

  const Icon = status === 'selected' ? CircleCheck : status === 'executing' ? Play : status === 'done' ? Check : Circle
  return <Icon className={cx('glyph tr-status', `is-${status}`)} role="img" aria-label={label} />
}
