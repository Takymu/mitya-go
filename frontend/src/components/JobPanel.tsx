import { useEffect, useRef, useState, type ReactNode } from 'react'
import { Lock } from 'lucide-react'

import { useObjectAction } from '../shell/ObjectCommands'
import { api } from '../api'
import { cx } from '../classes'
import { useEngineerColor } from '../colors'
import type { VisitChange } from '../derive'
import { displayAddress, stopsByOrder } from '../derive'
import {
  CANDIDATE_REASON,
  candidateDeltaKm,
  effectiveTier,
  engineerName,
  humanizeCodes,
  REASON_IS_RULE,
  REASON_LABEL,
  shiftedVisits,
  signed,
  SKILL_RU,
  TIER_LABEL,
  TRANSPORT_RU,
} from '../labels'
import { useT } from '../i18n/I18nProvider'
import { minutes, hhmm, departureMin } from '../time'
import type { NearestWindow, OrderExplanation, Plan, Scenario } from '../types'
import { AddressLink, Disclosure, EngineerName } from './common'
import type { CandidatePreview } from './MapView'
import { OrderTags } from '../inspector/OrderTags'
import { OrderStatusSection } from '../inspector/OrderTimeline'
import { useJobCandidates, type AssignResult } from './useJobCandidates'
import { CandidateRating } from './CandidateRating'
import { KernelFactors } from './KernelFactors'
import { OrderDetails, type ChangePlan } from './Stage2Details'
import './JobPanel.css'

export type { AssignResult } from './useJobCandidates'

interface JobPanelProps {
  plan: Plan
  scenario: Scenario
  orderId: string
  change: VisitChange | null
  changeText?: string | null
  busy: boolean
  reviewDisabled?: boolean
  now?: number | null
  onChange?: ChangePlan
  planLabel?: string | null
  detailsPlan?: Plan
  confirmation?: ReactNode
  explanations?: ReactNode
  officialWindow?: [string, string]
  parking?: string | null
  onGoToOrder: (id: string) => void
  onSelectEngineer: (id: string) => void
  onPreview: (preview: CandidatePreview | null) => void
  onAssign: (orderId: string, engineerId: string | null, position: number | 'best') => Promise<AssignResult>
}

function useNearestWindow(planId: string, orderId: string, unplaced: boolean, atTime: string | null): NearestWindow | null {
  const [nearest, setNearest] = useState<NearestWindow | null>(null)
  useEffect(() => {
    setNearest(null)
    if (!unplaced) {
      return
    }
    const controller = new AbortController()
    api
      .nearest(planId, orderId, controller.signal, atTime)
      .then(setNearest)
      .catch(() => setNearest(null))
    return () => controller.abort()
  }, [planId, orderId, unplaced, atTime])
  return nearest
}

export function JobPanel({ plan, scenario, orderId, change, changeText = null, busy, reviewDisabled = false, now = null, onChange, planLabel = null, detailsPlan = plan, confirmation, explanations, officialWindow, parking, onGoToOrder, onSelectEngineer, onPreview, onAssign }: JobPanelProps) {
  const t = useT()
  const { request, consume } = useObjectAction('order', orderId)
  const [transferOpen, setTransferOpen] = useState(false)
  const transferTarget = useRef({ orderId, planId: plan.id })
  const colorOf = useEngineerColor()
  const order = scenario.orders.find((o) => o.id === orderId)
  const ref = stopsByOrder(plan)[orderId]
  const unassigned = plan.unassigned.find((u) => u.order_id === orderId)
  const atTime = now === null ? null : hhmm(now)
  const locked = (ref?.stop.locked ?? false) || (now !== null && !!ref && departureMin(ref.stop) <= now)
  const { rows, setHover, picked, setPicked, pending, result, rowError, list, active, feasible, blocked, assign } = useJobCandidates({
    plan,
    orderId,
    enabled: transferOpen && Boolean(order && (ref || unassigned)),
    locked,
    assignedEngineerId: ref?.engineerId,
    atTime,
    onPreview,
    onAssign,
  })

  const nearest = useNearestWindow(plan.id, orderId, !ref && plan.params.travel_model !== 'kernel', atTime)
  const toggleTransfer = () => {
    if (transferOpen) {
      setPicked(null)
      setHover(null)
    }
    setTransferOpen(!transferOpen)
  }

  useEffect(() => {
    if (transferTarget.current.orderId !== orderId || transferTarget.current.planId !== plan.id) {
      transferTarget.current = { orderId, planId: plan.id }
      setTransferOpen(false)
    }
  }, [orderId, plan.id])

  useEffect(() => {
    if (request?.action === 'transfer' && consume()) {
      setTransferOpen(true)
    } else if (request?.action === 'unassign' && consume()) {
      void assign(null)
    }
  }, [request])

  if (!order) {
    return (
      <div className="panel">
        <p className="pad muted">{t('ui.planning.order.missing')}</p>
      </div>
    )
  }

  const tier = effectiveTier(order)
  const card = plan.explanations[orderId] as OrderExplanation | undefined
  const name = (id: string) => engineerName(scenario.engineers, id)
  const idle = (id: string) => !plan.routes.some((route) => route.engineer_id === id && route.stops.length > 0)
  const details = [TIER_LABEL[tier], order.work_type, order.required_transport && t('ui.planning.order.transport', { transport: TRANSPORT_RU[order.required_transport] })]

  return (
    <div className="panel" aria-label={t('ui.planning.order.title', { id: order.id })}>
      <div className="panel-scroll">
        <OrderStatusSection order={order} stop={ref?.stop} engineer={ref ? name(ref.engineerId) : undefined} now={now} />
        <div className="job-facts">
          <OrderTags order={order} planLabel={planLabel} />
          <div className="fact-grid">
            <span className="fact">
              <ClockGlyph />
              <b>{t('ui.planning.range', { start: officialWindow?.[0] ?? order.window_start, end: officialWindow?.[1] ?? order.window_end })}</b>
            </span>
            <span className="fact">
              <ToolGlyph />
              {t('ui.planning.order.work', { skill: SKILL_RU[order.skill].toLowerCase(), duration: order.duration_min })}
            </span>
          </div>
          {confirmation}
          <div className="fact">
            <PinGlyph />
            <span data-context-kind="address" data-context-id={order.id}>
              <AddressLink onGo={() => onGoToOrder(order.id)}>{displayAddress(order.address)}</AddressLink>
              {order.district && <span className="muted"> · {order.district}</span>}
            </span>
          </div>
          <div className="fact-line muted">{details.filter(Boolean).join(' · ')}</div>
          {parking && <div className="fact-line muted">{parking}</div>}
        </div>

        {(change || changeText) && (
          <div className="note info">
            {changeText ??
              (change && t('ui.planning.order.change', {
                before: name(change.before.engineerId),
                beforeVisit: change.before.position,
                beforeStart: change.before.stop.start,
                after: name(change.after.engineerId),
                afterVisit: change.after.position,
                afterStart: change.after.stop.start,
              }))}
          </div>
        )}

        {ref && (
          <div className={`status-block ${locked ? 'frozen' : 'ok'}`}>
            <div className="status-main">
              <EngineerName engineers={scenario.engineers} id={ref.engineerId} onClick={onSelectEngineer} />
              <span className="muted">{t('ui.planning.order.visit', { position: ref.position, total: ref.total })}</span>
              {locked && (
                <span className="tag frozen">
                  <Lock className="job-lock" aria-hidden="true" /> {t('ui.planning.locked')}
                </span>
              )}
            </div>
            <div className="status-times">
              {t('ui.planning.order.times', { arrival: ref.stop.arrival, wait: ref.stop.wait_min, start: ref.stop.start, finish: ref.stop.finish })}
              {ref.stop.late_min > 0 && <span className="warn-text"> · {t('ui.planning.late', { minutes: ref.stop.late_min })}</span>}
            </div>
            {card && (
              <Disclosure title={t('ui.planning.order.checks')}>
                <ul className="checks">
                  {card.checks.map((check, i) => (
                    <li key={i} className={check.ok ? 'ok' : 'bad'}>
                      {check.text}
                    </li>
                  ))}
                </ul>
                {card.travel && <p className="small">{card.travel}</p>}
              </Disclosure>
            )}
            {!locked && !planLabel && (
              <button type="button" className="job-transfer-trigger" aria-expanded={transferOpen} aria-controls="job-transfer-candidates" disabled={busy || pending !== null} onClick={toggleTransfer}>
                {t('ui.order-transfer.open')}
              </button>
            )}
          </div>
        )}

        {unassigned && (
          <div className={`status-block ${REASON_IS_RULE[unassigned.reason_code] ? 'bad' : 'warn'}`}>
            <div className="status-main">
              <b>{REASON_LABEL[unassigned.reason_code]}</b>
            </div>
            <div className="status-times">{unassigned.detail}</div>
            {nearest && <div className={cx('nearest', nearest.available && 'found')}>{nearest.text}</div>}
            <Disclosure title={t('ui.planning.order.serviceText')}>
              <p className="small diag">{humanizeCodes(unassigned.reason)}</p>
            </Disclosure>
            {!planLabel && (
              <button type="button" className="job-transfer-trigger" aria-expanded={transferOpen} aria-controls="job-transfer-candidates" disabled={busy || pending !== null} onClick={toggleTransfer}>
                {t('ui.order-transfer.open-assign')}
              </button>
            )}
          </div>
        )}

        {!ref && !unassigned && (
          <p className="pad muted">{order.attributes?.cancelled_at ? t('ui.planning.order.cancelledAt', { time: String(order.attributes.cancelled_at) }) : t('ui.planning.order.outside')}</p>
        )}

        {explanations}

        {result && (
          <div className={`note ${result.ok ? 'good' : 'bad'}`} role="status">
            {result.text}
          </div>
        )}

        {!locked && (ref || unassigned) && transferOpen && (
          <section className="cands" id="job-transfer-candidates">
            <div className="cands-head">
              <h3>{t(ref ? 'ui.order-transfer.title' : 'ui.order-transfer.title-assign')}</h3>
              {rows.state === 'ready' && <span className="muted small">{t('ui.planning.cands.count', { feasible: feasible.length, total: list.length })}</span>}
            </div>
            {rows.state === 'loading' && (
              <div className="cands-loading">
                <span className="spinner" /> {t('ui.planning.cands.loading')}
              </div>
            )}
            {rows.state === 'error' && <div className="note bad">{rows.text}</div>}
            {rows.state === 'ready' && (
              <ul className="cand-list" onMouseLeave={() => setHover(null)}>
                {feasible.map((row) => {
                  const isActive = active?.engineer_id === row.engineer_id
                  const isPicked = picked === row.engineer_id
                  const err = rowError?.id === row.engineer_id ? rowError.text : null
                  const reach = [row.arrival && t('ui.order-transfer.arrival', { time: row.arrival }), t('ui.planning.km', { km: signed(candidateDeltaKm(row)) })]
                  return (
                    <li key={row.engineer_id} className={cx('cand ok', isActive && 'active', isPicked && 'picked')} onMouseEnter={() => setHover(row.engineer_id)}>
                      <button type="button" className="cand-main" aria-pressed={isPicked} disabled={busy || pending !== null} onClick={() => setPicked(isPicked ? null : row.engineer_id)} onFocus={() => setHover(row.engineer_id)}>
                        <i className="dot" style={{ background: colorOf(row.engineer_id) }} />
                        <span className="cand-text">
                          <span className="cand-name">{name(row.engineer_id)}</span>
                          <span className="cand-sub">{reach.filter(Boolean).join(' · ')}</span>
                          <span className="cand-cost">{idle(row.engineer_id) ? t('ui.planning.cands.activates') : shiftedVisits(row)}</span>
                          <CandidateRating rating={row.rating} />
                        </span>
                      </button>
                      {err && <div className="cand-error">{err}</div>}
                    </li>
                  )
                })}
                {blocked.map((row) => (
                  <li key={row.engineer_id} className="cand no">
                    <span className="cand-main static">
                      <i className="dot" style={{ background: colorOf(row.engineer_id) }} />
                      <span className="cand-text">
                        <span className="cand-name">{name(row.engineer_id)}</span>
                        <span className="cand-reason">{row.reason ?? (row.reason_code ? CANDIDATE_REASON[row.reason_code] : t('ui.planning.cands.unfit'))}</span>
                        <CandidateRating rating={row.rating} />
                      </span>
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </section>
        )}
        {ref && !locked && !planLabel && (
          <button type="button" className="ghost small unassign" disabled={busy || pending !== null} onClick={() => { void assign(null) }}>
            {t('ui.planning.cands.unassign')}
          </button>
        )}
        {!planLabel && <KernelFactors key={`factors:${plan.id}:${order.id}`} planId={plan.id} orderId={order.id} />}
        <OrderDetails key={`${detailsPlan.id}:${order.id}`} order={order} plan={detailsPlan} stop={ref?.stop} nearest={nearest} now={now} busy={busy} reviewDisabled={reviewDisabled} onChange={onChange} engineers={scenario.engineers} />
      </div>
      {transferOpen && rows.state === 'ready' && (
        <div className="cand-dock" aria-live="polite">
          {active && active.feasible && (
            <div className="dock-preview">
              <div className="dock-head">
                <i className="dot" style={{ background: colorOf(active.engineer_id) }} />
                <b>{name(active.engineer_id)}</b>
                <span className="muted">
                  {active.position !== null && t('ui.planning.dock.visit', { position: active.position + 1 })}
                  {active.arrival && t('ui.planning.cands.arrival', { time: active.arrival })}
                  {active.start && active.start !== active.arrival && t('ui.planning.dock.start', { time: active.start })}
                </span>
              </div>
              {active.shifted.length ? (
                <ul className="shifted">
                  {active.shifted.map((s) => {
                    const d = minutes(s.to_start) - minutes(s.from_start)
                    return (
                      <li key={s.order_id} tabIndex={0} data-context-kind="order" data-context-id={s.order_id}>
                        <span>{s.order_id}</span>
                        <span>
                          {s.from_start} → <b>{s.to_start}</b>
                        </span>
                        <span className={d > 0 ? 'warn-text' : 'good-text'}>{t('ui.planning.dock.shift', { sign: d > 0 ? '+' : '−', minutes: Math.abs(d) })}</span>
                      </li>
                    )
                  })}
                </ul>
              ) : (
                <div className="dock-note muted">{t('ui.planning.dock.none')}</div>
              )}
            </div>
          )}
          <div className="job-transfer-actions">
            <button type="button" className="ghost" disabled={pending !== null} onClick={toggleTransfer}>
              {t('ui.order-transfer.cancel')}
            </button>
            <button type="button" disabled={!picked || busy || pending !== null} onClick={() => {
              const row = feasible.find((candidate) => candidate.engineer_id === picked)
              if (row) void assign(row).then((outcome) => { if (outcome.ok) setTransferOpen(false) })
            }}>
              {pending ? t('ui.order-transfer.sending') : t(ref ? 'ui.order-transfer.confirm' : 'ui.order-transfer.confirm-assign')}
            </button>
          </div>
        </div>
      )}
    </div>
  )
}

function PinGlyph() {
  return (
    <svg className="glyph" viewBox="0 0 16 16" aria-hidden>
      <path d="M8 1.5a4.5 4.5 0 0 0-4.5 4.5c0 3.4 4.5 8.5 4.5 8.5s4.5-5.1 4.5-8.5A4.5 4.5 0 0 0 8 1.5Z" fill="none" stroke="currentColor" strokeWidth="1.4" />
      <circle cx="8" cy="6" r="1.6" fill="currentColor" />
    </svg>
  )
}
function ClockGlyph() {
  return (
    <svg className="glyph" viewBox="0 0 16 16" aria-hidden>
      <circle cx="8" cy="8" r="6" fill="none" stroke="currentColor" strokeWidth="1.4" />
      <path d="M8 4.5V8l2.5 1.5" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
    </svg>
  )
}
function ToolGlyph() {
  return (
    <svg className="glyph" viewBox="0 0 16 16" aria-hidden>
      <path d="M10.5 2a3.5 3.5 0 0 0-3.2 4.9L2.5 11.7a1.3 1.3 0 0 0 1.8 1.8l4.8-4.8A3.5 3.5 0 0 0 14 5.5l-2 .5-1.5-1.5.5-2a3.6 3.6 0 0 0-.5 0Z" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" />
    </svg>
  )
}
