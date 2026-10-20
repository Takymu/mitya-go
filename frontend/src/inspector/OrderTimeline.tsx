import { useContext } from 'react'

import { useRealDay } from '../day/use-real-day'
import { useT } from '../i18n/I18nProvider'
import type { FieldStatus, Visit } from '../kernel/types'
import { EditorContext } from '../shell/editor-context'
import { departureMin, hhmm, minutes } from '../time'
import type { Order, Stop } from '../types'
import './order-timeline.css'

interface TimelineProps {
  order: Order
  stop?: Stop
  engineer?: string
  now: number | null
  execution?: { visit?: Visit; status?: FieldStatus }
}

export function OrderTimeline({ order, stop, engineer, now, execution }: TimelineProps) {
  const t = useT()
  const cancelled = typeof order.attributes.cancelled_at === 'string' ? order.attributes.cancelled_at : null
  const visit = execution?.visit
  const status = execution?.status
  const statusStage = status ? ['departed', 'arrived', 'started', 'finished'].indexOf(status.status) : -1
  const actualStage = visit?.finished ? 5 : statusStage >= 0 ? statusStage + 2 : 1
  const actualTimes = visit ? [visit.depart, visit.arrive, visit.start, visit.finish].map(hhmm) : []
  if (status && statusStage >= 0) {
    actualTimes[statusStage] = hhmm(status.t_s / 60)
  }
  const plannedTimes = stop ? [hhmm(departureMin(stop)), stop.arrival, stop.start, stop.finish] : []
  const hasVisit = Boolean(stop || visit || status)
  let wait = stop?.wait_min ?? 0
  if (execution) {
    wait = visit && actualStage >= 4 ? visit.start - visit.arrive : visit && actualStage === 3 && now !== null ? Math.max(0, Math.floor(now - visit.arrive)) : 0
  }
  const steps = [
    { key: 'accepted', time: null as string | null, at: -Infinity, detail: null as string | null },
    ...(hasVisit ? [
      { key: 'assigned', time: null, at: -Infinity, detail: engineer ?? null },
      ...['departed', 'arrived', 'started', 'finished'].map((key, index) => {
        const time = execution && actualStage >= index + 2 ? actualTimes[index] ?? null : plannedTimes[index] ?? null
        return { key, time, at: time ? minutes(time) : Infinity, detail: key === 'arrived' && wait > 0 ? t('ui.inspector.timeline.wait', { minutes: wait }) : null }
      }),
    ] : []),
    ...(cancelled ? [{ key: 'cancelled', time: cancelled, at: minutes(cancelled), detail: null }] : !hasVisit ? [{ key: 'unplaced', time: null, at: -Infinity, detail: null }] : []),
  ].filter((step) => cancelled === null || step.at <= minutes(cancelled))
  let current = now === null ? -1 : 0
  for (let index = 0; index < steps.length; index += 1) {
    if (now !== null && steps[index].at <= now) {
      current = index
    }
  }
  if (execution) {
    current = hasVisit ? actualStage : steps.length - 1
  }
  if (cancelled) {
    current = steps.length - 1
  }

  return (
    <section className="order-timeline" aria-label={t('ui.inspector.timeline.title')}>
      <div className="order-timeline-id">{order.id}</div>
      <ol>
        {steps.map((step, index) => (
          <li key={step.key} className={index === current ? 'current' : (now !== null || execution) && index > current ? 'future' : now === null && index > 1 ? 'planned' : 'complete'} aria-current={index === current ? 'step' : undefined}>
            <span className="order-timeline-marker" aria-hidden="true" />
            <span className="order-timeline-label">{t(`ui.inspector.timeline.${step.key}`)}</span>
            {step.time ? <time>{step.time}</time> : null}
            {step.detail ? <span className="order-timeline-detail">{step.detail}</span> : null}
          </li>
        ))}
      </ol>
    </section>
  )
}

export function OrderStatusSection(props: TimelineProps) {
  const editor = useContext(EditorContext)
  if (editor?.workspace === 'day') {
    return <DayOrderTimeline {...props} now={editor.sim.clock} />
  }
  return <OrderTimeline {...props} now={editor ? null : props.now} />
}

function DayOrderTimeline(props: TimelineProps) {
  const real = useRealDay()
  const editor = useContext(EditorContext)!
  if (!real.active) {
    return <OrderTimeline {...props} />
  }
  const route = Object.values(real.day?.actual ?? {}).find((item) => item.visits.some((visit) => visit.order_id === props.order.id))
  const visit = route?.visits.filter((item) => item.order_id === props.order.id).at(-1)
  const field = Object.values(real.field?.engineers ?? {}).find((engineer) => engineer.status?.order_id === props.order.id)
  const engineerId = field?.engineer_id ?? route?.engineer_id
  const engineer = editor.view.workspaceScenario?.engineers.find((item) => item.id === engineerId)?.name ?? props.engineer
  return <OrderTimeline {...props} engineer={engineer} now={real.day ? real.day.at_s / 60 : null} execution={{ visit, status: field?.status ?? undefined }} />
}
