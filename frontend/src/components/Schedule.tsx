import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

import { useObjectContextMenu } from '../shell/useObjectContextMenu'
import { cx } from '../classes'
import { useT } from '../i18n/I18nProvider'
import { candidateDeltaKm, engineerName, shiftedVisits, signed, type ScheduleView } from '../labels'
import type { Candidate, Plan, Scenario } from '../types'
import { useStoredChoice } from '../useStoredChoice'
import { DragPreview } from './DragPreview'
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
  onHoverEngineer?: (id: string | null) => void
  onAssign: (orderId: string, engineerId: string | null, position: number | 'best') => Promise<AssignResult>
  draggingOrder?: string | null
  onOrderDragEnd?: () => void
  onRefusal?: (text: string) => void
  dragRows?: { orderId: string; rows: Candidate[] } | null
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
  const { scenario, plan, previewing, onAssign, now } = props
  const t = useT()
  const context = useObjectContextMenu()
  const [drop, setDrop] = useState<Drop | null>(null)
  const [pending, setPending] = useState(false)
  const [carried, setCarried] = useState<{ orderId: string; rows: Candidate[] } | null>(null)
  const [over, setOver] = useState<string | null>(null)
  const cache = useRef(new Map<string, Candidate[]>())
  const carriedId = useRef<string | null>(null)
  const carrySeq = useRef(0)
  const dropSeq = useRef(0)
  const source = useRef(plan)
  source.current = plan
  const busyRef = useRef(props.busy)
  busyRef.current = props.busy
  const layout = useRef<HTMLDivElement>(null)
  const [share, setShare, resetShare] = useSplitShare('schedule-split', 0.56)
  const [open, setOpen] = useState(false)
  const [inPlace, setInPlace] = useState(false)
  const scrollShare = useRef<{ left: number; top: number } | null>(null)
  const [view, setView] = useStoredChoice<ScheduleView>('schedule-view', VIEW_KEYS, 'gantt')
  const shownView = props.dock && props.draggingOrder ? 'gantt' : view
  const name = (id: string) => engineerName(scenario.engineers, id)
  const showGantt = (!props.dock && !open) || shownView !== 'routes'
  const showTable = (props.dock || open) && shownView !== 'gantt'
  const covering = open && !inPlace
  const urgent = scenario.orders.some((order) => order.priority === 'urgent' || order.skill === 'emergency')
  const controls = <ExpandControls expanded={props.dock || open} view={shownView} onView={setView} onToggle={props.dock ? undefined : () => expand(!open)} />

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

  useLayoutEffect(() => {
    cache.current.clear()
    setCarried(null)
    setDrop(null)
    setPending(false)
    setOver(null)
    return () => {
      carrySeq.current += 1
      dropSeq.current += 1
    }
  }, [plan.id, plan.version])

  useEffect(() => {
    if (props.draggingOrder) {
      void onCarryVisit(props.draggingOrder)
      return
    }
    onCarryVisit(null)
  }, [props.draggingOrder, plan.id, plan.version])

  async function onCarryVisit(orderId: string | null) {
    const seq = ++carrySeq.current
    carriedId.current = orderId
    if (previewing) {
      return
    }
    if (!orderId) {
      setCarried(null)
      return
    }
    const supplied = props.dragRows?.orderId === orderId ? props.dragRows.rows : null
    if (supplied) {
      setCarried({ orderId, rows: supplied })
      return
    }
    const key = `${plan.id}:${plan.version ?? ''}:${orderId}:${now === null ? '' : hhmm(now)}`
    const known = cache.current.get(key)
    if (known) {
      setCarried({ orderId, rows: known })
      return
    }
    setCarried(null)
    const loaded = await fetchCandidates(plan.id, orderId, now === null ? null : hhmm(now))
    if (loaded.state === 'error' || carrySeq.current !== seq || carriedId.current !== orderId) {
      return
    }
    cache.current.set(key, loaded.rows)
    setCarried({ orderId, rows: loaded.rows })
  }

  async function onDropVisit(orderId: string, engineerId: string) {
    if (previewing || pending || busyRef.current) {
      return
    }
    const seq = ++dropSeq.current
    const refuse = (text: string) => {
      setDrop({ orderId, engineerId, state: 'error', text })
      props.onRefusal?.(text)
    }
    setDrop({ orderId, engineerId, state: 'loading' })
    const key = `${plan.id}:${plan.version ?? ''}:${orderId}:${now === null ? '' : hhmm(now)}`
    const supplied = (props.dragRows?.orderId === orderId ? props.dragRows.rows : null) ?? cache.current.get(key)
    const loaded = supplied ? { state: 'ready' as const, rows: supplied } : await fetchCandidates(plan.id, orderId, now === null ? null : hhmm(now))
    if (dropSeq.current !== seq) {
      return
    }
    if (loaded.state === 'error') {
      refuse(loaded.text)
      return
    }
    const row = loaded.rows.find((item) => item.engineer_id === engineerId)
    if (!row) {
      refuse(t('ui.planning.schedule.notCandidate', { name: name(engineerId) }))
      return
    }
    if (!row.feasible) {
      refuse(t('ui.planning.schedule.cannot', { name: name(engineerId), order: orderId, reason: row.reason ?? t('ui.planning.cands.unfit') }))
      return
    }
    if (busyRef.current) {
      setDrop(null)
      return
    }
    setPending(true)
    const outcome = await onAssign(orderId, engineerId, row.position ?? 'best')
    if (!outcome.ok && source.current.id === plan.id && source.current.version === plan.version) {
      props.onRefusal?.(outcome.text)
    }
    if (dropSeq.current !== seq) {
      return
    }
    setPending(false)
    setDrop({ orderId, engineerId, state: outcome.ok ? 'done' : 'error', text: outcome.text })
    setCarried(null)
    setOver(null)
    props.onOrderDragEnd?.()
    if (outcome.ok) {
      window.setTimeout(() => {
        if (dropSeq.current === seq) {
          setDrop((current) => (current?.orderId === orderId && current.state === 'done' ? null : current))
        }
      }, 2500)
    }
  }

  const body = (
    <div className={cx('schedule', open && 'sc-full')} ref={layout} {...context.handlers} style={{ gridTemplateRows: scheduleRows(props.dock || open, shownView, share) }}>
      {context.menu}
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
          {drop && <DropCard drop={drop} name={name} pending={pending} onClose={() => setDrop(null)} />}
          {carried && over && (
            <DragPreview scenario={scenario} plan={plan} orderId={carried.orderId} engineerId={over} row={carried.rows.find((row) => row.engineer_id === over) ?? null} />
          )}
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
              onHoverEngineer={props.onHoverEngineer}
              onDropVisit={onDropVisit}
              onCarryVisit={onCarryVisit}
              onOverEngineer={setOver}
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
              onHoverEngineer={props.onHoverEngineer}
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
  pending: boolean
  onClose: () => void
}

function DropCard({ drop, name, pending, onClose }: DropCardProps) {
  const t = useT()

  return (
    <div className={`drop-card ${drop.state}`} role="status">
      {drop.state === 'loading' && (
        <>
          <span className="spinner" /> {t('ui.planning.schedule.checking', { order: drop.orderId, name: name(drop.engineerId) })}
        </>
      )}
      {drop.state === 'ready' && (
        <span>
          {t('ui.planning.schedule.give', { order: drop.orderId, name: name(drop.engineerId), km: signed(candidateDeltaKm(drop.row)) })}
          {drop.row.arrival && t('ui.planning.cands.arrival', { time: drop.row.arrival })}, {shiftedVisits(drop.row)}
        </span>
      )}
      {(drop.state === 'error' || drop.state === 'done') && <span>{pending ? '…' : drop.text}</span>}
      {drop.state !== 'done' && (
        <button type="button" className="ghost small" onClick={onClose}>
          {t('ui.planning.schedule.close')}
        </button>
      )}
    </div>
  )
}

function scheduleRows(open: boolean, view: ScheduleView, share: number): string {
  if (!open || view !== 'both') {
    return 'minmax(0, 1fr)'
  }
  return `fit-content(${share * 100}%) var(--split-track) minmax(0, 1fr)`
}

interface ExpandControlsProps {
  expanded: boolean
  view: ScheduleView
  onView: (view: ScheduleView) => void
  onToggle?: () => void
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
      {onToggle && (
        <button type="button" className="ghost small" onClick={onToggle} aria-pressed={expanded}>
          {t(expanded ? 'ui.planning.schedule.collapse' : 'ui.planning.schedule.expand')}
        </button>
      )}
    </div>
  )
}
