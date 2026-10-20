import { lazy, Suspense, useContext, useEffect, useMemo, useRef, useState, useSyncExternalStore } from 'react'

import { DataContext, useCompare, useFieldView, usePluginQuery } from '../../data/hooks'
import { addressWithoutCity } from '../../derive'
import { useT } from '../../i18n/I18nProvider'
import { formatDate, formatDuration, formatKm } from '../../i18n/format'
import type { DayView, EngineerView, Message, Plan, PlanView, Window } from '../../kernel/types'
import { canPress, currentIndex, dayRows, lateMinutes, routeChanges, shiftOf, stampFor, steps, type DayRow, type Mark, type RouteChange, type Stage, type Step } from './engineer-day'
import { createMarkStore, isTokenRejected, pushFieldEvents, sendPosition, statusEvent } from './field'
import { ReviewNotices, ReviewScore, type DayReview } from './EngineerFeedback'

interface EngineerDayProps {
  view: PlanView
  plan: Plan
  day: DayView | null
  engineer: EngineerView
  token: string
  onDenied: () => void
  onNextDay?: () => void
}

const SEEN_KEY = 'engineer-app.seen.'
const METERS_PER_KM = 1000
const SECONDS_PER_MINUTE = 60
const EngineerNavigation = lazy(() => import('./EngineerNavigation').then((module) => ({ default: module.EngineerNavigation })))

export function EngineerDay({ view, plan, day, engineer, token, onDenied, onNextDay }: EngineerDayProps) {
  const t = useT()
  const store = useContext(DataContext)
  const dayId = view.day.id
  const field = useFieldView(dayId)
  const reviews = usePluginQuery<DayReview[]>('execution-facts.mine', { day_id: dayId })
  const marks = useMemo(
    () =>
      createMarkStore(`${dayId}.${engineer.id}`, async (orderId, stage, atS, sentId) => {
        try {
          await pushFieldEvents(dayId, [statusEvent(engineer.id, orderId, stage, atS)], sentId, token)
        } catch (error) {
          if (isTokenRejected(error)) {
            onDenied()
          }
          throw error
        }
        store.invalidate()
        sendPosition(dayId, engineer.id, atS, token)
      }),
    [dayId, engineer.id, store, token, onDenied],
  )
  const marked = useSyncExternalStore(marks.subscribe, marks.marks, marks.marks)
  const away = useSyncExternalStore(marks.subscribe, marks.away, marks.away)
  const interrupted = useMemo(() => new Set(Object.entries(away).filter(([, mark]) => mark.state === 'sent').map(([orderId]) => orderId)), [away])
  const clockS = day?.clock_s ?? null
  const rows = dayRows(view.routes[engineer.id], view.orders, day?.actual[engineer.id], marked, field.data?.engineers[engineer.id]?.status, interrupted)
  const current = currentIndex(rows)
  const changes = useRouteChanges(plan, engineer.id)
  const added = new Set(changes.filter((change) => change.kind === 'added').map((change) => change.orderId))
  const done = rows.filter((row) => row.finished).length
  const shift = shiftOf(engineer)
  const row = current < 0 ? null : rows[current]
  const [navigating, setNavigating] = useState(false)
  const navigatorButton = useRef<HTMLButtonElement>(null)
  const wasNavigating = useRef(false)
  const atS = clockS === null ? null : stampFor(clockS, { ...marked, ...Object.fromEntries(rows.map((row) => [row.visit.order_id, row.marks])) }, field.data?.engineers[engineer.id]?.status?.t_s)
  const ended = clockS !== null && atS === null
  const ready = canPress(atS, shift) && field.data !== null

  useEffect(() => {
    if (!navigating && wasNavigating.current) {
      navigatorButton.current?.focus()
    }
    wasNavigating.current = navigating
  }, [navigating])

  function press(stage: Stage) {
    if (atS === null || row === null || !ready || !steps(row).some((step) => step.stage === stage && (step.state === 'next' || step.state === 'failed'))) {
      return
    }
    void marks.press(row.visit.order_id, stage, atS)
  }

  function interrupt() {
    if (atS === null || row === null || !ready) {
      return
    }
    void marks.interrupt(row.visit.order_id, atS)
  }

  return (
    <>
      {navigating && row !== null ? (
        <Suspense fallback={<div className="ea-scroll" role="status">{t('ui.engineer-app.loading')}</div>}>
          <EngineerNavigation view={view} engineer={engineer} rows={rows} current={current} onBack={() => setNavigating(false)} />
        </Suspense>
      ) : <div className="ea-scroll" role="region" aria-label={t('ui.engineer-app.route')} tabIndex={0}>
        <DayHeader engineer={engineer} date={view.day.date} shift={shift} done={done} total={rows.length} />
        {ended && <div className="ea-empty" role="status">
          <p>{t('engineer-app.day-ended')}</p>
          {onNextDay && <button type="button" className="ea-quiet" onClick={onNextDay}>{t('engineer-app.next-day')}</button>}
        </div>}
        <ReviewNotices reviews={reviews.data} />
        {row === null ? (
          <p className="ea-empty">{t(rows.length === 0 ? 'ui.engineer-app.no-orders' : 'ui.engineer-app.all-done')}</p>
        ) : (
          <CurrentCard row={row} number={current + 1} total={rows.length} isNew={added.has(row.visit.order_id)} lateMin={clockS === null ? 0 : lateMinutes(row, clockS)} />
        )}
        <ChangeNotice key={plan.id} plan={plan} engineerId={engineer.id} changes={changes} view={view} day={day} />
        <DayList rows={rows} current={current} added={added} reviews={reviews.data ?? []} />
      </div>}
      {row !== null && <StepBar key={row.visit.order_id} steps={steps(row)} ready={ready} onNavigate={navigating || row.order?.point == null ? undefined : () => setNavigating(true)} navigatorButton={navigatorButton} onPress={press} away={away[row.visit.order_id]} onInterrupt={interrupt} />}
    </>
  )
}

function useRouteChanges(plan: Plan, engineerId: string): RouteChange[] {
  const changed = plan.parent_id !== null && plan.events.length > 0
  const compare = useCompare(changed ? plan.parent_id : null, changed ? plan.id : null)
  if (!changed || compare.data === null) {
    return []
  }

  return routeChanges(compare.data.visits, engineerId)
}

function DayHeader({ engineer, date, shift, done, total }: { engineer: EngineerView; date: string; shift: Window | null; done: number; total: number }) {
  const t = useT()

  return (
    <header className="ea-head">
      <h1 className="ea-name">{engineer.name}</h1>
      <p className="ea-meta">
        <span>{formatDate(date)}</span>
        {shift && <span>{t('ui.engineer-app.shift', { start: shift.start, end: shift.end })}</span>}
      </p>
      <div className="ea-progress">
        <span>{t('ui.engineer-app.progress', { done, total })}</span>
        <progress max={Math.max(total, 1)} value={done} aria-hidden="true" />
      </div>
    </header>
  )
}

interface ChangeNoticeProps {
  plan: Plan
  engineerId: string
  changes: RouteChange[]
  view: PlanView
  day: DayView | null
}

function ChangeNotice({ plan, engineerId, changes, view, day }: ChangeNoticeProps) {
  const t = useT()
  const seenKey = `${SEEN_KEY}${plan.id}.${engineerId}`
  const [seen, setSeen] = useState(() => readSeen(seenKey))
  if (seen || changes.length === 0) {
    return null
  }
  const at = eventMinute(plan, day)
  const addresses = new Map(view.orders.map((order) => [order.id, order.point === null ? order.id : addressWithoutCity(order.point.address)]))

  function close() {
    writeSeen(seenKey)
    setSeen(true)
  }

  return (
    <details className="ea-changes">
      <summary>
        <span className="ea-changes-title">{at === null ? t('ui.engineer-app.changed') : t('ui.engineer-app.changed-at', { at })}</span>
        <span className="ea-changes-count">{t('ui.engineer-app.change-count', { count: changes.length })}</span>
      </summary>
      <ul>
        {changes.map((change) => (
          <li key={change.orderId} className={`ea-change ea-change-${change.kind}`}>
            <span className="ea-tag">{t(`ui.engineer-app.change.${change.kind}`)}</span>
            <span className="ea-change-time">{changeTime(t, change)}</span>
            <span className="ea-change-place">{addresses.get(change.orderId) ?? change.orderId}</span>
          </li>
        ))}
      </ul>
      <button type="button" className="ea-quiet" onClick={close}>
        {t('ui.engineer-app.seen')}
      </button>
    </details>
  )
}

function eventMinute(plan: Plan, day: DayView | null): number | null {
  let latest: number | null = null
  for (const event of day?.events ?? []) {
    if (plan.events.includes(event.id)) {
      latest = Math.max(latest ?? 0, event.at)
    }
  }

  return latest
}

function changeTime(t: ReturnType<typeof useT>, change: RouteChange): string {
  if (change.kind === 'shifted' && change.before !== null && change.after !== null) {
    return t('ui.engineer-app.moved-time', { before: change.before, after: change.after })
  }
  const minute = change.after ?? change.before

  return minute === null ? '' : t('ui.engineer-app.time', { at: minute })
}

interface CurrentCardProps {
  row: DayRow
  number: number
  total: number
  isNew: boolean
  lateMin: number
}

function CurrentCard({ row, number, total, isNew, lateMin }: CurrentCardProps) {
  const t = useT()
  const { visit, order } = row
  const point = order?.point ?? null
  const emergency = isEmergency(row)

  return (
    <article className={emergency ? 'ea-card ea-card-emergency' : 'ea-card'} aria-label={t('ui.engineer-app.now', { number, total })}>
      {emergency && <p className="ea-card-alarm">{t('ui.engineer-app.emergency')}</p>}
      <p className="ea-card-kicker">
        {t('ui.engineer-app.now', { number, total })}
        {isNew && <span className="ea-tag">{t('ui.engineer-app.new')}</span>}
      </p>
      <h2 className="ea-card-title">{workOf(row)}</h2>
      {point && <p className="ea-card-address">{addressWithoutCity(point.address)}</p>}
      {lateMin > 0 && <p className="ea-late">{t('ui.engineer-app.late', { duration: formatDuration(lateMin) })}</p>}
      <dl className="ea-facts">
        <Fact label={t('ui.engineer-app.window')} value={windowText(t, row)} />
        <Fact label={t('ui.engineer-app.arrive')} value={t('ui.engineer-app.time', { at: visit.arrive })} />
        <Fact label={t('ui.engineer-app.work')} value={formatDuration(visit.finish - visit.start)} />
        <Fact label={t('ui.engineer-app.road')} value={`${formatDuration(visit.travel_min)} · ${formatKm(visit.travel_m / METERS_PER_KM)}`} />
      </dl>
    </article>
  )
}

function windowText(t: ReturnType<typeof useT>, row: DayRow): string {
  const window = row.order?.window ?? null
  if (isEmergency(row)) {
    return t('ui.engineer-app.urgent')
  }
  if (window === null) {
    return t('ui.engineer-app.any-time')
  }

  return t('ui.engineer-app.range', { start: window.start, end: window.end })
}

function Fact({ label, value }: { label: string; value: string }) {
  return (
    <div>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  )
}

function isEmergency(row: DayRow): boolean {
  return row.order?.fields.skill === 'emergency'
}

function Tags({ row, isNew }: { row: DayRow; isNew: boolean }) {
  const t = useT()

  return (
    <>
      {isEmergency(row) && <span className="ea-tag ea-tag-emergency">{t('ui.engineer-app.emergency')}</span>}
      {isNew && <span className="ea-tag">{t('ui.engineer-app.new')}</span>}
    </>
  )
}

function DayList({ rows, current, added, reviews }: { rows: DayRow[]; current: number; added: Set<string>; reviews: DayReview[] }) {
  const t = useT()
  if (rows.length === 0) {
    return null
  }

  return (
    <section className="ea-list" aria-label={t('ui.engineer-app.list')}>
      <h2>{t('ui.engineer-app.list')}</h2>
      <ol>
        {rows.map((row, index) => (
          <li key={row.visit.order_id} className={rowClass(row, index === current)} aria-current={index === current ? 'step' : undefined}>
            <span className="ea-row-number">{index + 1}</span>
            <span className="ea-row-time">{t('ui.engineer-app.time', { at: row.visit.arrive })}</span>
            <span className="ea-row-main">
              <span className="ea-row-work">
                {workOf(row)}
                <Tags row={row} isNew={added.has(row.visit.order_id)} />
              </span>
              <span className="ea-row-address">{row.order?.point ? addressWithoutCity(row.order.point.address) : row.visit.order_id}</span>
              <span className="ea-row-address">{t('ui.engineer-app.window')}: {windowText(t, row)}</span>
            </span>
            {row.finished && <span className="ea-row-state">{t('ui.engineer-app.row-done', { at: finishMinute(row) })}</span>}
            {row.finished && reviews.filter((review) => review.order_id === row.visit.order_id).map((review) => <ReviewScore key={review.order_id} review={review} />)}
            {row.interrupted && <span className="ea-row-state ea-row-state-interrupted">{t('ui.engineer-app.row-interrupted')}</span>}
          </li>
        ))}
      </ol>
    </section>
  )
}

function rowClass(row: DayRow, isCurrent: boolean): string {
  if (isCurrent) {
    return 'ea-row ea-row-current'
  }
  if (row.interrupted) {
    return 'ea-row ea-row-interrupted'
  }

  return row.finished ? 'ea-row ea-row-done' : 'ea-row'
}

function finishMinute(row: DayRow): number {
  const mark = row.marks.finished

  return mark?.state === 'sent' ? Math.floor(mark.atS / SECONDS_PER_MINUTE) : row.visit.finish
}

function workOf(row: DayRow): string {
  const work = row.order?.fields.work_type

  return typeof work === 'string' ? work : row.visit.order_id
}

interface StepBarProps {
  steps: Step[]
  ready: boolean
  onNavigate?: () => void
  navigatorButton: React.RefObject<HTMLButtonElement>
  onPress: (stage: Stage) => void
  away: Mark | undefined
  onInterrupt: () => void
}

export function StepBar({ steps: shown, ready, onNavigate, navigatorButton, onPress, away, onInterrupt }: StepBarProps) {
  const t = useT()
  const [confirming, setConfirming] = useState(false)
  const active = shown.find((step) => step.state !== 'done')
  if (active === undefined) {
    return null
  }
  const pressable = ready && (active.state === 'next' || active.state === 'failed')

  return (
    <footer className="ea-steps">
      {active.state === 'failed' && (
        <p className="ea-failed" role="alert">
          {failedText(t, shown)}
        </p>
      )}
      <ol className="ea-track" aria-label={t('ui.engineer-app.steps')} aria-live="polite">
        {shown.map((step) => (
          <li key={step.stage} className={`ea-track-item ea-track-${step.state}`}>
            <span>{t(`ui.engineer-app.step.${step.stage}`)}</span>
            {step.state === 'done' && <span className="ea-track-time">{t('ui.engineer-app.time', { at: step.minute })}</span>}
          </li>
        ))}
      </ol>
      <div className={onNavigate ? 'ea-actions' : 'ea-actions ea-actions-single'}>
        <button
          type="button"
          className={`ea-primary ea-primary-${active.state}`}
          disabled={!pressable}
          aria-disabled={!pressable}
          aria-busy={active.state === 'sending' || undefined}
          onClick={() => {
            if (pressable) {
              onPress(active.stage)
            }
          }}
        >
          <span className="ea-primary-name">{t(`ui.engineer-app.step.${active.stage}`)}</span>
          <span className="ea-primary-note">{stepNote(t, active)}</span>
        </button>
        {onNavigate && (
          <button type="button" className="ea-secondary" ref={navigatorButton} onClick={onNavigate}>
            {t('ui.engineer-app.navigator')}
          </button>
        )}
        <div className="ea-away">
          {confirming ? (
            <div className="ea-confirm" role="group" aria-label={t('ui.engineer-app.away-confirm')}>
              <p>{t('ui.engineer-app.away-confirm')}</p>
              <button
                type="button"
                className="ea-danger"
                autoFocus
                disabled={!ready || away?.state === 'sending' || active.state === 'sending'}
                onClick={() => {
                  setConfirming(false)
                  onInterrupt()
                }}
              >
                {away?.state === 'sending' ? t('ui.engineer-app.sending') : t('ui.engineer-app.away-yes')}
              </button>
              <button type="button" className="ea-secondary" onClick={() => setConfirming(false)}>
                {t('ui.common.cancel')}
              </button>
            </div>
          ) : (
            <button
              type="button"
              className="ea-danger ea-away-open"
              disabled={!ready || away?.state === 'sending' || away?.state === 'sent' || active.state === 'sending'}
              onClick={() => setConfirming(true)}
            >
              {away?.state === 'failed' ? t('ui.engineer-app.retry') : t('ui.engineer-app.away')}
            </button>
          )}
          {away?.state === 'failed' && <p className="ea-failed" role="alert">{t('ui.engineer-app.away-failed')}</p>}
        </div>
      </div>
    </footer>
  )
}

function failedText(t: ReturnType<typeof useT>, shown: Step[]): string {
  const reason: Message | null | undefined = shown.find((step) => step.state === 'failed')?.reason
  const text = reason ? t(reason) : null

  return text === null || text === reason?.key ? t('ui.engineer-app.failed') : t('ui.engineer-app.failed-because', { reason: text })
}

function stepNote(t: ReturnType<typeof useT>, step: Step): string {
  if (step.state === 'sending') {
    return t('ui.engineer-app.sending')
  }
  if (step.state === 'failed') {
    return t('ui.engineer-app.retry')
  }
  return t('ui.engineer-app.plan-time', { at: step.minute })
}

function readSeen(key: string): boolean {
  try {
    return localStorage.getItem(key) !== null
  } catch {
    return false
  }
}

function writeSeen(key: string) {
  try {
    localStorage.setItem(key, '1')
  } catch {
    return
  }
}
