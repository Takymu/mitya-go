import { useMap } from 'react-leaflet'

import { displayAddress } from '../derive'
import { orderPoint } from '../geo'
import { useT } from '../i18n/I18nProvider'
import { SKILL_RU, TRANSPORT_RU } from '../labels'
import { goToPoint } from '../map-focus'
import { visitSteps, type VisitStep } from '../order-status'
import { departureMin, hhmm } from '../time'
import type { Engineer, Order, Stop, Unassigned } from '../types'
import { RequiredToggle } from './common'
import '../order-card.css'

export interface OrderCardVisit {
  engineer: Engineer
  color: string
  n: number
  total: number
  stop: Stop | null
}

export function PinIcon() {
  return (
    <svg className="oc-pin" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true">
      <path
        d="M12 22s7-6.2 7-12a7 7 0 1 0-14 0c0 5.8 7 12 7 12Z"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.8"
        strokeLinejoin="round"
      />
      <circle cx="12" cy="10" r="2.6" fill="currentColor" />
    </svg>
  )
}

interface OrderCardProps {
  order: Order
  visit: OrderCardVisit | null
  unassigned: Unassigned | null
  now: number
  onSelectEngineer: (engineerId: string | null) => void
  required: boolean
  onToggleRequired: () => void
}

export function OrderCard({ order, visit, unassigned, now, onSelectEngineer, required, onToggleRequired }: OrderCardProps) {
  const t = useT()

  return (
    <div className="oc">
      <div className="oc-head">
        <span className="oc-id">{order.id}</span>
        {order.priority === 'urgent' && <span className="oc-urgent">{t('ui.map.order.urgent')}</span>}
        <RequiredToggle on={required} onToggle={onToggleRequired} />
        <div className="oc-work">{t('ui.map.order.work', { work: order.work_type || SKILL_RU[order.skill], minutes: order.duration_min })}</div>
      </div>
      <Address order={order} />
      <div className="oc-window">
        <span className="oc-window-title">{t('ui.map.order.windowTitle')}</span>
        <span className="oc-window-time">{t('ui.map.order.range', { start: order.window_start, end: order.window_end })}</span>
      </div>
      {visit && <EngineerRow visit={visit} onSelectEngineer={onSelectEngineer} />}
      {visit?.stop && <Timeline stop={visit.stop} now={now} />}
      {!visit && (
        <div className="oc-unplaced">
          <div className="oc-unplaced-title">{t('ui.map.order.unplacedTitle')}</div>
          <div>{unassigned ? unassigned.detail : t('ui.map.order.outside')}</div>
        </div>
      )}
    </div>
  )
}

function Address({ order }: { order: Order }) {
  const map = useMap()
  const point = orderPoint(order)
  const address = displayAddress(order.address)

  return (
    <div className="oc-address">
      <PinIcon />
      <div>
        {point ? (
          <button type="button" className="oc-link" onClick={() => goToPoint(map, point)}>
            {address}
          </button>
        ) : (
          <span>{address}</span>
        )}
        {order.district && <div className="oc-sub">{order.district}</div>}
      </div>
    </div>
  )
}

function EngineerRow({ visit, onSelectEngineer }: { visit: OrderCardVisit; onSelectEngineer: (engineerId: string | null) => void }) {
  const map = useMap()
  const t = useT()
  const open = () => {
    map.closePopup()
    onSelectEngineer(visit.engineer.id)
  }

  return (
    <div className="oc-engineer">
      <span className="oc-swatch" style={{ background: visit.color }} />
      <div>
        <button type="button" className="oc-link" onClick={open}>
          {visit.engineer.name}
        </button>
        <div className="oc-sub">{t('ui.map.order.visit', { transport: TRANSPORT_RU[visit.engineer.transport], n: visit.n, total: visit.total })}</div>
      </div>
    </div>
  )
}

function Timeline({ stop, now }: { stop: Stop; now: number }) {
  const t = useT()

  return (
    <>
      <ol className="oc-timeline">
        {visitSteps(stop, now).map((step) => (
          <StepRow key={step.key} step={step} stop={stop} />
        ))}
      </ol>
      {(stop.locked || stop.late_min > 0) && (
        <div className="oc-flags">
          {stop.locked && <span className="oc-flag frozen">{t('ui.map.order.locked')}</span>}
          {stop.late_min > 0 && <span className="oc-flag late">{t('ui.map.order.late', { minutes: stop.late_min })}</span>}
        </div>
      )}
    </>
  )
}

function StepRow({ step, stop }: { step: VisitStep; stop: Stop }) {
  const t = useT()
  const time = step.key === 'waiting' ? t('ui.map.step.until', { time: stop.start }) : step.time

  return (
    <li className={`oc-step ${step.state}`}>
      <span className="oc-dot">{step.state === 'done' && <CheckIcon />}</span>
      <div className="oc-step-body">
        <div className="oc-step-line">
          <span className="oc-step-label">{t(`ui.map.step.${step.key}`)}</span>
          {time && <span className="oc-step-time">{time}</span>}
        </div>
        {step.state === 'current' && step.key !== 'finished' && <div className="oc-step-note">{t(`ui.map.step.now.${step.key}`, stepTimes(stop))}</div>}
      </div>
    </li>
  )
}

function stepTimes(stop: Stop) {
  return { departure: hhmm(departureMin(stop)), arrival: stop.arrival, start: stop.start, finish: stop.finish }
}

function CheckIcon() {
  return (
    <svg viewBox="0 0 12 12" width="8" height="8" aria-hidden="true">
      <path d="M2.5 6.4 5 8.8l4.5-5.2" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

interface OrderHintProps {
  order: Order
  visit: OrderCardVisit | null
}

export function OrderHint({ order, visit }: OrderHintProps) {
  const t = useT()

  return (
    <div className="oc-hint">
      <b>{order.id}</b> · {t('ui.map.order.window', { start: order.window_start, end: order.window_end })}
      <br />
      {visit ? (
        <>
          {visit.engineer.name}
          {visit.stop && `, ${visit.stop.start}`}
        </>
      ) : (
        <span className="oc-hint-warn">{t('ui.map.order.unplaced')}</span>
      )}
    </div>
  )
}
