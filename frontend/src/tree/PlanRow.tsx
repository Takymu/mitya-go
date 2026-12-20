import { Fragment, useEffect, useRef, useState, type CSSProperties, type FocusEvent } from 'react'
import { createPortal } from 'react-dom'
import { ArrowLeftRight, Check, Circle, CircleCheck, Play, RotateCw } from 'lucide-react'

import { cx } from '../classes'
import { useLastCompute } from '../data/last-compute'
import type { Translator } from '../i18n/i18n'
import { formatKm } from '../i18n/format'
import { useT } from '../i18n/I18nProvider'
import type { Message } from '../kernel/types'
import type { PlanStatus, PlanSummary, TreePlan } from './project-tree'

const ENGINE_NAMES: Record<string, string> = { 'engine-external': 'Rust', 'engine-ortools': 'OR-Tools' }

export interface Figure {
  text: string
  warn: boolean
}

interface PlanRowProps {
  plan: TreePlan
  current: boolean
  locked: boolean
  busy?: boolean
  openTotal: number | null
  onOpen: () => void
  onHover: (plan: TreePlan | null) => void
  onCompare: (() => void) | null
  onSelect: (() => void) | null
  onRecompute?: () => void
}

export function PlanRow({ plan, current, locked, busy = false, openTotal, onOpen, onHover, onCompare, onSelect, onRecompute }: PlanRowProps) {
  const t = useT()
  const compute = useLastCompute()
  const staleLabel = t(plan.edited ? 'ui.tree.plan.needs-recompute' : 'ui.tree.plan.stale')
  const staleReason = plan.staleReason ? t(plan.staleReason) : staleLabel
  const status = plan.stale ? staleLabel : plan.running ? t('ui.tree.status.running') : t(`ui.tree.status.${plan.status}`)
  const summary = summaryText(t, plan)
  const compareLabel = t('ui.tree.plan.compare')
  const compareHint = t('ui.tree.plan.compare-accepted')
  const selectLabel = t('ui.tree.plan.select')
  const figures = figureParts(t, plan.summary, openTotal)
  const notes = plan.notes ?? []
  const engineName = (id: unknown) => ENGINE_NAMES[String(id)] ?? (id === 'engine-baseline' ? t('ui.tree.plan.baseline') : String(id))
  const named = (note: Message): Message => note.key.startsWith('kernel.engine.') && note.params ? { ...note, params: { ...note.params, engine: engineName(note.params.engine), next: engineName(note.params.next) } } : note
  const engineSwitch = notes.map(named).find((note) => note.key === 'kernel.engine.fallback' || note.key === 'kernel.engine.unavailable')
  const notesId = notes.length > 0 ? `tr-notes-${plan.id}` : undefined
  const notesButton = useRef<HTMLButtonElement>(null)
  const notesPanel = useRef<HTMLDivElement>(null)
  const [notesPosition, setNotesPosition] = useState<CSSProperties | null>(null)
  const progress = plan.progress ?? (plan.running && compute?.state === 'running' ? compute.progress : null)
  const percent = progress === null || progress === undefined ? null : Math.round(progress * 100)
  const leave = (event: FocusEvent<HTMLDivElement>) => {
    if (!event.currentTarget.contains(event.relatedTarget)) {
      onHover(null)
    }
  }
  useEffect(() => {
    if (!notesPosition) return
    notesPanel.current?.focus()
    const dismiss = () => setNotesPosition(null)
    const dismissOnScroll = (event: Event) => {
      if (!(event.target instanceof Node) || !notesPanel.current?.contains(event.target)) {
        setNotesPosition(null)
      }
    }
    const close = (event: MouseEvent | globalThis.KeyboardEvent) => {
      if (event instanceof KeyboardEvent && event.key === 'Escape') {
        event.stopPropagation()
        setNotesPosition(null)
        notesButton.current?.focus()
      } else if (event instanceof MouseEvent && !notesButton.current?.contains(event.target as Node) && !notesPanel.current?.contains(event.target as Node)) {
        setNotesPosition(null)
      }
    }
    document.addEventListener('keydown', close, true)
    document.addEventListener('mousedown', close, true)
    window.addEventListener('resize', dismiss)
    document.addEventListener('scroll', dismissOnScroll, true)
    return () => {
      document.removeEventListener('keydown', close, true)
      document.removeEventListener('mousedown', close, true)
      window.removeEventListener('resize', dismiss)
      document.removeEventListener('scroll', dismissOnScroll, true)
    }
  }, [notesPosition])
  const toggleNotes = () => {
    if (notesPosition) {
      setNotesPosition(null)
      return
    }
    const row = notesButton.current!.closest('.tr-plan')!.getBoundingClientRect()
    const panel = notesButton.current!.closest('.tr-left')!.getBoundingClientRect()
    const gap = parseFloat(getComputedStyle(document.documentElement).getPropertyValue('--popover-gap'))
    const width = Math.min(panel.width, window.innerWidth - 2 * gap)
    const toRight = window.innerWidth - panel.right >= width + gap
    setNotesPosition({
      width,
      left: toRight ? panel.right + gap : Math.max(gap, panel.left - width - gap),
      ...(row.top > window.innerHeight / 2 ? { bottom: window.innerHeight - row.bottom } : { top: row.top }),
    })
  }

  return (
    <div
      className={cx('tr-plan', current && 'is-current', plan.running && 'is-running', plan.stale && 'is-stale')}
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
        title={summary ? `${plan.name}\n${status} · ${summary}` : `${plan.name}\n${status}`}
        disabled={locked && !plan.running}
        onClick={onOpen}
      >
        <StatusMark status={plan.status} running={plan.running} label={status} />
        <span className="tr-plan-text">
          <span className="tr-plan-title">
            <span className="tr-plan-name">{plan.name}</span>
          </span>
          {(plan.stale || plan.baseline || plan.recommended || percent !== null || engineSwitch) && (
            <span className="tr-plan-meta">
              {plan.stale && <span className="tr-badge tr-stale" title={staleReason}>{staleLabel}</span>}
              {plan.baseline && <span className="tr-badge">{t('ui.tree.plan.baseline')}</span>}
              {engineSwitch && <span className="tr-badge tr-engine-switch" title={t(engineSwitch)}>{t('ui.tree.plan.engine-switch', { engine: String(engineSwitch.params?.engine), next: String(engineSwitch.params?.next) })}</span>}
              {plan.recommended && <span className="tr-badge tr-recommended">{t('ui.tree.plan.recommended')}</span>}
              {percent !== null && <span className="tr-plan-percent">{t('ui.tree.plan.progress', { percent })}</span>}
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
        <button ref={notesButton} type="button" className="tr-badge tr-notes-mark" title={t('ui.tree.plan.notes.hint')} aria-label={`${t('ui.tree.plan.notes', { count: notes.length })}. ${t('ui.tree.plan.notes.hint')}`} aria-expanded={Boolean(notesPosition)} aria-controls={notesPosition ? notesId : undefined} onClick={toggleNotes}>
          {t('ui.tree.plan.notes', { count: notes.length })}
        </button>
      )}
      {notesPosition && createPortal(
        <div ref={notesPanel} className="tr-plan-notes" id={notesId} role="region" aria-label={t('ui.tree.plan.notes.hint')} tabIndex={-1} style={notesPosition}>
          {notes.map((note, index) => <div key={`${note.key}-${index}`} className="tr-note" title={t(named(note))}>{note.key === 'travel-basic.estimate' ? t('ui.tree.plan.notes.estimate', { mode: note.params?.mode ?? 'other' }) : t(named(note))}</div>)}
        </div>, document.body,
      )}
      <span className="tr-plan-actions">
        <button type="button" className="tr-act" aria-label={compareLabel} title={compareHint} disabled={locked || busy || onCompare === null} onClick={onCompare ?? undefined}>
          <ArrowLeftRight className="glyph" aria-hidden="true" />
        </button>
        {plan.stale && onRecompute ? (
          <button type="button" className="tr-act" aria-label={t('ui.tree.plan.recompute')} aria-description={staleReason} title={`${t('ui.tree.plan.recompute')}
${staleReason}`} disabled={locked || busy} onClick={onRecompute}>
            <RotateCw className="glyph" strokeWidth="var(--line-2)" aria-hidden="true" />
          </button>
        ) : onSelect && !plan.stale ? (
          <button type="button" className="tr-act" aria-label={selectLabel} title={selectLabel} disabled={locked || busy} onClick={onSelect}>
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
