import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react'

import { cx } from '../classes'
import { useEngineerFocus } from '../colors'
import { displayAddress, ordersById } from '../derive'
import { useT } from '../i18n/I18nProvider'
import { departureMin, hhmm, minutes } from '../time'
import { startPlaces, type StartPlace } from '../geo'
import type { Candidate, Engineer, Plan, Scenario } from '../types'
import { LockIcon } from './common'
import { PLACE_TITLE, PlaceMark } from './PlaceCard'
import './Gantt.css'

export interface Ghost {
  engineerId: string
  orderId: string
  start: string
  finish: string
  kind: 'moved' | 'removed'
  title?: string
}

type Line =
  | { kind: 'place'; place: StartPlace; count: number }
  | { kind: 'shift'; key: string; start: string; end: string; count: number }
  | { kind: 'engineer'; engineer: Engineer }
  | { kind: 'divider'; key: string; count: number }

const shiftKey = (engineer: Engineer) => `${engineer.shift_start}-${engineer.shift_end}`

function dragLines(shown: Engineer[], rows: Map<string, Candidate>): Line[] {
  const ordered = [...shown].sort((a, b) => {
    const left = rows.get(a.id)
    const right = rows.get(b.id)
    if (Boolean(left?.feasible) !== Boolean(right?.feasible)) {
      return left?.feasible ? -1 : 1
    }
    if (!left?.feasible || !right?.feasible) {
      return 0
    }
    return minutes(left.arrival ?? '99:99') - minutes(right.arrival ?? '99:99')
  })
  const firstRefused = ordered.findIndex((engineer) => !rows.get(engineer.id)?.feasible)
  return ordered.flatMap((engineer, index): Line[] => {
    const row: Line = { kind: 'engineer', engineer }
    if (index !== firstRefused) {
      return [row]
    }
    return [{ kind: 'divider', key: 'divider', count: ordered.length - firstRefused }, row]
  })
}

function groupedLines(scenario: Scenario, shown: Engineer[]): Line[] {
  const visible = new Set(shown.map((engineer) => engineer.id))
  const crews = startPlaces(scenario)
    .map((place) => ({ place, crew: place.engineers.filter((engineer) => visible.has(engineer.id)) }))
    .filter(({ crew }) => crew.length > 0)
  return crews.flatMap(({ place, crew }) => {
    const shifts = new Map<string, Engineer[]>()
    for (const engineer of [...crew].sort((a, b) => minutes(a.shift_start) - minutes(b.shift_start))) {
      shifts.set(shiftKey(engineer), [...(shifts.get(shiftKey(engineer)) ?? []), engineer])
    }
    const lines: Line[] = crews.length > 1 ? [{ kind: 'place', place, count: crew.length }] : []
    for (const [key, engineers] of shifts) {
      if (shifts.size > 1) {
        lines.push({ kind: 'shift', key: `${place.key}|${key}`, start: engineers[0].shift_start, end: engineers[0].shift_end, count: engineers.length })
      }
      lines.push(...engineers.map((engineer): Line => ({ kind: 'engineer', engineer })))
    }
    return lines
  })
}

interface GanttProps {
  scenario: Scenario
  plan: Plan
  now: number | null
  nowLabel: string
  selectedOrder: string | null
  selectedEngineer: string | null
  changed: Set<string>
  unavailable: Set<string>
  onSelectOrder: (orderId: string) => void
  onSelectEngineer: (engineerId: string | null) => void
  onHoverEngineer?: (engineerId: string | null) => void
  onDropVisit: (orderId: string, engineerId: string) => void
  onCarryVisit: (orderId: string | null) => void
  carried: { orderId: string; rows: Candidate[] } | null
  dropTarget: { orderId: string; engineerId: string } | null
  onOverEngineer?: (engineerId: string | null) => void
  ghosts?: Ghost[]
  added?: Set<string>
  received?: Set<string>
  rows?: Set<string>
  readOnly?: boolean
  detailed?: boolean
  describe?: (orderId: string) => string | undefined
}

function LunchIcon() {
  return (
    <svg
      className="g-lunch-icon"
      viewBox="0 0 12 12"
      width="11"
      height="11"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M2.5 1.5v3a1 1 0 0 0 2 0v-3" />
      <path d="M3.5 1.5v9" />
      <path d="M8.5 1.5v9" />
      <path d="M8.5 1.5c1.5 0 2 1.2 2 3s-.5 2.5-2 2.5" />{/* ds-allow-hardcode: данные контура SVG */}
    </svg>
  )
}

const NOW_LABEL_CLEARANCE_MIN = 50

export function Gantt({
  scenario,
  plan,
  now,
  nowLabel,
  selectedOrder,
  selectedEngineer,
  changed,
  unavailable,
  onSelectOrder,
  onSelectEngineer,
  onHoverEngineer,
  onDropVisit,
  onCarryVisit,
  carried,
  dropTarget,
  onOverEngineer,
  ghosts = [],
  added,
  received,
  rows,
  readOnly = false,
  detailed = false,
  describe,
}: GanttProps) {
  const t = useT()
  const focus = useEngineerFocus()
  const [dragging, setDragging] = useState<{ orderId: string; from: string } | null>(null)
  const [over, setOver] = useState<string | null>(null)
  const [settling, setSettling] = useState(false)
  const wasCarried = useRef(carried)

  useEffect(() => {
    const was = wasCarried.current
    wasCarried.current = carried
    if (was !== null && carried === null) {
      setSettling(true)
      const timer = window.setTimeout(() => setSettling(false), 220)
      return () => window.clearTimeout(timer)
    }
  }, [carried])

  const rowNodes = useRef(new Map<string, HTMLDivElement>())
  const rowTops = useRef(new Map<string, number>())

  useLayoutEffect(() => {
    const animate = typeof window.matchMedia !== 'function' || !window.matchMedia('(prefers-reduced-motion: reduce)').matches
    const next = new Map<string, number>()
    for (const [id, node] of rowNodes.current) {
      const top = node.offsetTop
      next.set(id, top)
      const previous = rowTops.current.get(id)
      if (!animate || previous === undefined || previous === top) {
        continue
      }
      node.style.transition = 'none'
      node.style.transform = `translateY(${previous - top}px)`
      node.getBoundingClientRect()
      node.style.transition = ''
      node.style.transform = ''
    }
    rowTops.current = next
  })

  const shown = useMemo(() => scenario.engineers.filter((engineer) => !rows || rows.has(engineer.id)), [scenario.engineers, rows])
  const shownIds = useMemo(() => new Set(shown.map((engineer) => engineer.id)), [shown])
  const isShown = (engineerId: string) => shownIds.has(engineerId)
  const finishes = [
    ...plan.routes.filter((r) => isShown(r.engineer_id)).flatMap((r) => r.stops.map((s) => minutes(s.finish))),
    ...ghosts.filter((g) => isShown(g.engineerId)).map((g) => minutes(g.finish)),
  ]
  const from = Math.floor(Math.min(...shown.map((e) => minutes(e.shift_start)), 9 * 60) / 60) * 60
  const to = Math.ceil(Math.max(...shown.map((e) => minutes(e.shift_end)), ...finishes, 18 * 60) / 60) * 60
  const span = Math.max(to - from, 60)
  const pct = (value: number) => ((value - from) / span) * 100
  const nowShown = now !== null && now >= from && now <= to
  const nearNow = (value: number) => nowShown && Math.abs(value - now!) < NOW_LABEL_CLEARANCE_MIN
  const hours: number[] = []
  for (let h = from / 60; h <= to / 60; h += 1) hours.push(h)
  const orders = ordersById(scenario)
  const carriedRows = useMemo(() => new Map((carried?.rows ?? []).map((row) => [row.engineer_id, row] as const)), [carried])
  const lines: Line[] = useMemo(
    () => (readOnly ? shown.map((engineer) => ({ kind: 'engineer', engineer })) : carried ? dragLines(shown, carriedRows) : groupedLines(scenario, shown)),
    [readOnly, shown, carried, carriedRows, scenario],
  )

  return (
    <div className={cx('gantt', dragging && 'dragging', detailed && 'detailed', settling && 'settling')}>
      <div className="g-axis">
        <div className="g-name" />
        <div className="g-track">
          {hours.filter((h) => !nearNow(h * 60)).map((h) => (
            <span key={h} className="g-hour" style={{ left: `${pct(h * 60)}%` }}>
              {hhmm(h * 60)}
            </span>
          ))}
          {nowShown && (
            <span className="g-now-label" style={{ left: `${pct(now)}%` }}>
              {nowLabel}
            </span>
          )}
        </div>
      </div>
      {lines.map((line) => {
        if (line.kind === 'place') {
          return (
            <div key={`place-${line.place.key}`} className="g-group">
              <PlaceMark kind={line.place.kind} />
              <span className="g-group-kind">{PLACE_TITLE[line.place.kind]}</span>
              <span className="g-group-address">{displayAddress(line.place.address)}</span>
              <span className="muted">{line.count}</span>
            </div>
          )
        }
        if (line.kind === 'divider') {
          return (
            <div key={line.key} className="g-divider" role="separator">
              <span>{t('ui.planning.drag.cannot', { count: line.count })}</span>
            </div>
          )
        }
        if (line.kind === 'shift') {
          return (
            <div key={`shift-${line.key}`} className="g-shift-head">
              <span className="g-shift-label">
                {t('ui.planning.shift', { start: line.start, end: line.end })} <span className="muted">{line.count}</span>
              </span>
              <div className="g-track">
                <span
                  className="g-shift-span"
                  style={{ left: `${pct(minutes(line.start))}%`, width: `${((minutes(line.end) - minutes(line.start)) / span) * 100}%` }}
                />
              </div>
            </div>
          )
        }
        const engineer = line.engineer
        const route = plan.routes.find((r) => r.engineer_id === engineer.id)
        const color = focus.colorOf(engineer.id)
        const dim = focus.dimmed(engineer.id)
        const cue = focus.cueOf(engineer.id)
        const nameSelected = focus.active ? focus.selected.has(engineer.id) : selectedEngineer === engineer.id
        const isOver = over === engineer.id && carried !== null
        const verdictKnown = carried !== null
        const carriedRow = carriedRows.get(engineer.id)
        const allowed = verdictKnown && carriedRow?.feasible === true
        const refused = verdictKnown && !allowed
        const refusal = refused ? (carriedRow?.reason ?? t('ui.planning.cands.unfit')) : null
        const isTarget = dropTarget?.engineerId === engineer.id
        return (
          <div
            key={engineer.id}
            ref={(node) => {
              if (node === null) {
                rowNodes.current.delete(engineer.id)
              } else {
                rowNodes.current.set(engineer.id, node)
              }
            }}
            className={cx('g-row', dim && 'dim', isOver && 'over', isTarget && 'target', allowed && 'can', refused && 'cannot', unavailable.has(engineer.id) && 'off')}
            title={refusal ?? undefined}
            onMouseEnter={() => onHoverEngineer?.(engineer.id)}
            onMouseLeave={() => onHoverEngineer?.(null)}
            onFocus={() => onHoverEngineer?.(engineer.id)}
            onBlur={(event) => {
              if (!event.currentTarget.contains(event.relatedTarget as Node | null)) {
                onHoverEngineer?.(null)
              }
            }}
            onDragOver={(e) => {
              if (!dragging && carried === null) {
                return
              }
              e.preventDefault()
              setOver(engineer.id)
              onOverEngineer?.(engineer.id)
            }}
            onDragLeave={() => {
              setOver((v) => (v === engineer.id ? null : v))
              onOverEngineer?.(null)
            }}
            onDrop={(e) => {
              e.preventDefault()
              const orderId = e.dataTransfer.getData('text/plain') || dragging?.orderId || carried?.orderId
              setOver(null)
              setDragging(null)
              onOverEngineer?.(null)
              onCarryVisit(null)
              if (orderId && dragging?.from !== engineer.id) {
                onDropVisit(orderId, engineer.id)
              }
            }}
          >
            <button
              type="button"
              data-context-kind="engineer"
              data-context-id={engineer.id}
              className={`g-name ${nameSelected ? 'on' : ''}`}
              onClick={() => onSelectEngineer(selectedEngineer === engineer.id ? null : engineer.id)}
            >
              <i className="dot" style={{ background: route?.stops.length ? color : 'transparent', borderColor: color }} />
              <span className="g-name-text">{engineer.name}</span>
              {refused && <span className="g-refusal">{refusal}</span>}
              <span className="g-count">{route?.stops.length || ''}</span>
            </button>
            <div className="g-track">
              <div
                className="g-shift"
                style={{
                  left: `${pct(minutes(engineer.shift_start))}%`,
                  width: `${((minutes(engineer.shift_end) - minutes(engineer.shift_start)) / span) * 100}%`,
                }}
              />
              {route?.break && (
                <div
                  className="g-lunch"
                  title={t('ui.planning.gantt.lunchTitle', { start: route.break.start, end: route.break.finish })}
                  style={{
                    left: `${pct(minutes(route.break.start))}%`,
                    width: `${((minutes(route.break.finish) - minutes(route.break.start)) / span) * 100}%`,
                  }}
                >
                  <LunchIcon />
                  <span className="g-lunch-label">{t('ui.planning.gantt.lunch')}</span>
                </div>
              )}
              {route?.stops.map((stop) => {
                const arrival = minutes(stop.arrival)
                const depart = departureMin(stop)
                const start = minutes(stop.start)
                const finish = minutes(stop.finish)
                const order = orders[stop.order_id]
                const title = [
                  stop.order_id,
                  t('ui.planning.range', { start: stop.start, end: stop.finish }),
                  order?.external_id && t('ui.planning.gantt.export', { id: order.external_id }),
                  stop.locked && t('ui.planning.locked'),
                  stop.late_min > 0 && t('ui.planning.late', { minutes: stop.late_min }),
                ]
                const cls = [
                  'g-work',
                  stop.locked ? 'locked' : '',
                  changed.has(stop.order_id) ? 'changed' : '',
                  selectedOrder === stop.order_id ? 'selected' : '',
                  stop.late_min > 0 ? 'late' : '',
                  order?.priority === 'urgent' || order?.skill === 'emergency' ? 'urgent' : '',
                  added?.has(stop.order_id) ? 'added' : '',
                  received?.has(stop.order_id) ? 'received' : '',
                  cue === 'alt' ? 'cue-alt' : '',
                  detailed ? 'detailed' : '',
                ].filter(Boolean).join(' ')
                return (
                  <span key={stop.order_id}>
                    <div
                      className="g-travel"
                      style={{ left: `${pct(depart)}%`, width: `${((arrival - depart) / span) * 100}%` }}
                    />
                    {stop.wait_min > 0 && (
                      <div className="g-wait" style={{ left: `${pct(arrival)}%`, width: `${(stop.wait_min / span) * 100}%` }} />
                    )}
                    <div
                      data-context-kind="order"
                      data-context-id={stop.order_id}
                      className={cls}
                      role="button"
                      tabIndex={0}
                      draggable={!stop.locked && !readOnly}
                      onDragStart={(e) => {
                        e.dataTransfer.setData('text/plain', stop.order_id)
                        e.dataTransfer.effectAllowed = 'move'
                        setDragging({ orderId: stop.order_id, from: engineer.id })
                        onCarryVisit(stop.order_id)
                      }}
                      onDragEnd={() => {
                        setDragging(null)
                        setOver(null)
                        onCarryVisit(null)
                      }}
                      onClick={() => onSelectOrder(stop.order_id)}
                      onKeyDown={(e) => e.key === 'Enter' && onSelectOrder(stop.order_id)}
                      style={{
                        left: `${pct(start)}%`,
                        width: `${Math.max((finish - start) / span, 0.006) * 100}%`,
                        ['--c' as string]: color,
                      }}
                      title={describe?.(stop.order_id) ?? title.filter(Boolean).join(' · ')}
                    >
                      <span className="g-work-content">
                        {stop.locked && <LockIcon />}
                        {received?.has(stop.order_id) && <span aria-hidden>←</span>}
                        <span className="g-order-id">{stop.order_id}</span>
                        {detailed && order && <span className="g-work-detail">{order.work_type}</span>}
                        {detailed && order?.address && <span className="g-work-detail">{displayAddress(order.address)}</span>}
                      </span>
                    </div>
                  </span>
                )
              })}
              {ghosts
                .filter((ghost) => ghost.engineerId === engineer.id)
                .map((ghost) => (
                  <div
                    key={`${ghost.kind}-${ghost.orderId}`}
                    className={`g-ghost ${ghost.kind}`}
                    title={ghost.title ?? t('ui.planning.gantt.ghost', { id: ghost.orderId, start: ghost.start, end: ghost.finish })}
                    style={{
                      left: `${pct(minutes(ghost.start))}%`,
                      width: `${Math.max((minutes(ghost.finish) - minutes(ghost.start)) / span, 0.006) * 100}%`,
                      ['--c' as string]: color,
                    }}
                  />
                ))}
              {now !== null && <div className="g-now" style={{ left: `${pct(now)}%` }} />}
            </div>
          </div>
        )
      })}
    </div>
  )
}
