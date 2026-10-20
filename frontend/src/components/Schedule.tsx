import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

import { cx } from '../classes'
import { useT } from '../i18n/I18nProvider'
import { candidateDeltaKm, engineerName, shiftedVisits, signed, type ScheduleView } from '../labels'
import type { Candidate, Plan, Scenario } from '../types'
import { useStoredChoice } from '../useStoredChoice'
import { Gantt } from './Gantt'
import type { AssignResult } from './JobPanel'
import { RouteTable } from './RouteTable'
import { SplitHandle, useSplitShare } from './SplitHandle'
import { fetchCandidates } from './useJobCandidates'
import { hhmm } from '../time'
import './Schedule.css'

interface ScheduleProps {
  scenario: Scenario
  plan: Plan
  now: number | null
  nowLabel: string
  selectedOrder: string | null
  selectedEngineer: string | null
  changed: Set<string>
  unavailable: Set<string>
  busy: boolean
  previewing: boolean
  onSelectOrder: (id: string) => void
  onGoToOrder: (id: string) => void
  onSelectEngineer: (id: string | null) => void
  onAssign: (orderId: string, engineerId: string | null, position: number | 'best') => Promise<AssignResult>
  dock?: boolean
}

const noChanges = new Set<string>()
const VIEW_KEYS: readonly ScheduleView[] = ['gantt', 'routes', 'both']

type Drop =
  | { orderId: string; engineerId: string; state: 'loading' }
  | { orderId: string; engineerId: string; state: 'ready'; row: Candidate }
  | { orderId: string; engineerId: string; state: 'error'; text: string }
  | { orderId: string; engineerId: string; state: 'done'; text: string }

export function Schedule(props: ScheduleProps) {
  const { scenario, plan, busy, previewing, onAssign, now } = props
  const t = useT()
  const [drop, setDrop] = useState<Drop | null>(null)
  const [pending, setPending] = useState(false)
  const [carried, setCarried] = useState<{ orderId: string; rows: Candidate[] } | null>(null)
  const cache = useRef(new Map<string, Candidate[]>())
  const carriedId = useRef<string | null>(null)
  const layout = useRef<HTMLDivElement>(null)
  const [share, setShare, resetShare] = useSplitShare('schedule-split', 0.56)
  const [open, setOpen] = useState(false)
  const [inPlace, setInPlace] = useState(false)
  const scrollShare = useRef<{ left: number; top: number } | null>(null)
  const [view, setView] = useStoredChoice<ScheduleView>('schedule-view', VIEW_KEYS, 'gantt')
  const name = (id: string) => engineerName(scenario.engineers, id)
  const showGantt = !open || view !== 'routes'
  const showTable = open && view !== 'gantt'
  const covering = open && !inPlace
  const urgent = scenario.orders.some((order) => order.priority === 'urgent' || order.skill === 'emergency')
  const controls = <ExpandControls expanded={open} view={view} onView={setView} onToggle={() => expand(!open)} />

  function expand(next: boolean) {
    const gantt = layout.current?.querySelector('.sched-gantt .sched-scroll')
    scrollShare.current = gantt ? { left: gantt.scrollLeft / Math.max(gantt.scrollWidth, 1), top: gantt.scrollTop / Math.max(gantt.scrollHeight, 1) } : { left: 0, top: 0 }
    setInPlace(next && layout.current?.closest('.sh-view.is-max') != null)
    setOpen(next)
  }

  useLayoutEffect(() => {
    const shell = document.querySelector<HTMLElement>('.sh-root')
    if (!covering || !shell) {
      return
    }
    shell.inert = true
    return () => {
      shell.inert = false
    }
  }, [covering])

  useLayoutEffect(() => {
    const share = scrollShare.current
    if (share === null) {
      return
    }
    scrollShare.current = null
    const gantt = layout.current?.querySelector('.sched-gantt .sched-scroll')
    if (gantt) {
      gantt.scrollLeft = share.left * gantt.scrollWidth
      gantt.scrollTop = share.top * gantt.scrollHeight
    }
    layout.current?.querySelector<HTMLButtonElement>('.expand-controls > button[aria-pressed]')?.focus()
  }, [open])

  useEffect(() => {
    if (!open) {
      return
    }
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') {
        event.stopPropagation()
        expand(false)
      }
    }
    window.addEventListener('keydown', onKey, true)
    return () => window.removeEventListener('keydown', onKey, true)
  }, [open])

  useEffect(() => {
    cache.current.clear()
  }, [plan.id])

  async function onCarryVisit(orderId: string | null) {
    if (previewing) {
      return
    }
    carriedId.current = orderId
    if (!orderId) {
      setCarried(null)
      return
    }
    const key = `${plan.id}:${orderId}:${now === null ? '' : hhmm(now)}`
    const known = cache.current.get(key)
    if (known) {
      setCarried({ orderId, rows: known })
      return
    }
    setCarried(null)
    const loaded = await fetchCandidates(plan.id, orderId, undefined, now === null ? null : hhmm(now))
    if (loaded.state === 'error') {
      return
    }
    cache.current.set(key, loaded.rows)
    if (carriedId.current === orderId) {
      setCarried({ orderId, rows: loaded.rows })
    }
  }

  async function onDropVisit(orderId: string, engineerId: string) {
    if (previewing) {
      return
    }
    setDrop({ orderId, engineerId, state: 'loading' })
    const loaded = await fetchCandidates(plan.id, orderId, undefined, now === null ? null : hhmm(now))
    if (loaded.state === 'error') {
      setDrop({ orderId, engineerId, state: 'error', text: loaded.text })
      return
    }
    const row = loaded.rows.find((r) => r.engineer_id === engineerId)
    if (!row) {
      setDrop({ orderId, engineerId, state: 'error', text: t('ui.planning.schedule.notCandidate', { name: name(engineerId) }) })
    } else {
      setDrop({ orderId, engineerId, state: 'ready', row })
    }
  }

  async function confirm(row: Candidate) {
    if (!drop) {
      return
    }
    setPending(true)
    const outcome = await onAssign(drop.orderId, row.engineer_id, row.position ?? 'best')
    setPending(false)
    setDrop(outcome.ok ? { ...drop, state: 'done', text: outcome.text } : { ...drop, state: 'error', text: outcome.text })
  }

  const body = (
    <div className={cx('schedule', open && 'sc-full')} ref={layout} style={{ gridTemplateRows: scheduleRows(open, view, share) }}>
      {showGantt && (
        <section className="sched-gantt">
          <div className="sched-head">
            <h2>{t('ui.planning.schedule.title')}</h2>
            <div className="legend">
              <span>
                <i className="sw work" /> {t('ui.planning.schedule.work')}
              </span>
              {urgent && (
                <span>
                  <i className="sw urgent" /> {t('ui.planning.schedule.urgent')}
                </span>
              )}
              {props.changed.size > 0 && (
                <span>
                  <i className="sw changed" /> {t('ui.planning.schedule.changed')}
                </span>
              )}
              <span>
                <i className="sw travel" /> {t('ui.planning.schedule.travel')}
              </span>
              <span>
                <i className="sw wait" /> {t('ui.planning.schedule.wait')}
              </span>
              <span>
                <i className="sw lunch" /> {t('ui.planning.gantt.lunch')}
              </span>
              <span>
                <i className="sw locked" /> {t('ui.planning.locked')}
              </span>
              {props.now !== null && (
                <span>
                  <i className="sw now" /> {props.nowLabel}
                </span>
              )}
            </div>
            {controls}
          </div>
          {drop && <DropCard drop={drop} name={name} busy={busy} pending={pending} previewing={previewing} onConfirm={confirm} onClose={() => setDrop(null)} />}
          <div className="sched-scroll">
            <Gantt
              scenario={scenario}
              plan={plan}
              now={props.now}
              nowLabel={props.nowLabel}
              selectedOrder={props.selectedOrder}
              selectedEngineer={props.selectedEngineer}
              changed={props.changed}
              unavailable={props.unavailable}
              onSelectOrder={props.onSelectOrder}
              onSelectEngineer={props.onSelectEngineer}
              onDropVisit={onDropVisit}
              onCarryVisit={onCarryVisit}
              carried={carried}
              dropTarget={drop && drop.state !== 'done' ? { orderId: drop.orderId, engineerId: drop.engineerId } : null}
              detailed={open}
            />
          </div>
        </section>
      )}
      {showGantt && showTable && <SplitHandle container={layout} share={share} onShare={setShare} onReset={resetShare} label={t('ui.planning.schedule.split')} />}
      {showTable && (
        <section className="sched-table">
          <div className="sched-head">
            <h2>{t('ui.planning.schedule.routes')}</h2>
            {props.selectedEngineer && (
              <button type="button" className="ghost small" onClick={() => props.onSelectEngineer(null)}>
                {t('ui.planning.schedule.allEngineers')}
              </button>
            )}
            {!showGantt && controls}
          </div>
          <div className="sched-scroll">
            <RouteTable
              scenario={scenario}
              plan={plan}
              selectedOrder={props.selectedOrder}
              selectedEngineer={props.selectedEngineer}
              changed={previewing ? noChanges : props.changed}
              onSelectOrder={props.onSelectOrder}
              onGoToOrder={props.onGoToOrder}
              onSelectEngineer={props.onSelectEngineer}
            />
          </div>
        </section>
      )}
    </div>
  )

  return covering ? createPortal(body, document.body) : body
}

interface DropCardProps {
  drop: Drop
  name: (id: string) => string
  busy: boolean
  pending: boolean
  previewing: boolean
  onConfirm: (row: Candidate) => void
  onClose: () => void
}

function DropCard({ drop, name, busy, pending, previewing, onConfirm, onClose }: DropCardProps) {
  const t = useT()
  const close = (
    <button type="button" className="ghost small" onClick={onClose}>
      {t(drop.state === 'ready' && drop.row.feasible ? 'ui.planning.schedule.cancel' : 'ui.planning.schedule.close')}
    </button>
  )

  return (
    <div className={`drop-card ${drop.state}`} role="status">
      {drop.state === 'loading' && (
        <>
          <span className="spinner" /> {t('ui.planning.schedule.checking', { order: drop.orderId, name: name(drop.engineerId) })}
        </>
      )}
      {drop.state === 'ready' && drop.row.feasible && (
        <>
          <span>
            {t('ui.planning.schedule.give', { order: drop.orderId, name: name(drop.engineerId), km: signed(candidateDeltaKm(drop.row)) })}
            {drop.row.arrival && t('ui.planning.cands.arrival', { time: drop.row.arrival })}, {shiftedVisits(drop.row)}
          </span>
          <button type="button" className="primary small" disabled={busy || pending || previewing} onClick={() => onConfirm(drop.row)}>
            {pending ? '…' : t('ui.planning.cands.giveButton')}
          </button>
          {close}
        </>
      )}
      {drop.state === 'ready' && !drop.row.feasible && (
        <>
          <span>{t('ui.planning.schedule.cannot', { name: name(drop.engineerId), order: drop.orderId, reason: drop.row.reason ?? t('ui.planning.cands.unfit') })}</span>
          {close}
        </>
      )}
      {(drop.state === 'error' || drop.state === 'done') && (
        <>
          <span>{drop.text}</span>
          {close}
        </>
      )}
    </div>
  )
}

function scheduleRows(open: boolean, view: ScheduleView, share: number): string {
  if (!open || view !== 'both') {
    return 'minmax(0, 1fr)'
  }
  return `fit-content(${share * 100}%) 10px minmax(0, 1fr)`
}

interface ExpandControlsProps {
  expanded: boolean
  view: ScheduleView
  onView: (view: ScheduleView) => void
  onToggle: () => void
}

function ExpandControls({ expanded, view, onView, onToggle }: ExpandControlsProps) {
  const t = useT()

  return (
    <div className="expand-controls">
      {expanded && (
        <div className="seg" role="tablist" aria-label={t('ui.planning.schedule.views')}>
          {VIEW_KEYS.map((key) => (
            <button key={key} type="button" role="tab" aria-selected={view === key} className={view === key ? 'on' : ''} onClick={() => onView(key)}>
              {t(`ui.planning.schedule.view.${key}`)}
            </button>
          ))}
        </div>
      )}
      <button type="button" className="ghost small" onClick={onToggle} aria-pressed={expanded}>
        {t(expanded ? 'ui.planning.schedule.collapse' : 'ui.planning.schedule.expand')}
      </button>
    </div>
  )
}
