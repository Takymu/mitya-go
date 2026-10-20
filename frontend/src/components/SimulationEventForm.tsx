import { useEffect, useState } from 'react'

import { api } from '../api'
import { displayAddress } from '../derive'
import type { LatLon } from '../geo'
import { useT } from '../i18n/I18nProvider'
import { tr } from '../i18n/i18n'
import type { EngineerState } from '../sim'
import { departureMin, hhmm, minutes } from '../time'
import type { EventKind, Plan, PlanEvent, Scenario, WorkType } from '../types'
import './SimulationEventForm.css'

const WINDOW_STARTS = ['10:00', '12:00', '14:00', '16:00', '18:00']
const WINDOW_LENGTH_MIN = 120

function initialEngineerId(plan: Plan, scenario: Scenario, states: EngineerState[], clock: number): string {
  const nextAvailable = states
    .filter((state) => state.done < state.total && ['idle', 'onsite', 'waiting'].includes(state.status) && (state.until ?? 0) > clock)
    .sort((a, b) => (a.until ?? Infinity) - (b.until ?? Infinity))[0]
  const busiestRoute = [...plan.routes].filter((route) => route.stops.length).sort((a, b) => b.stops.length - a.stops.length)[0]
  return nextAvailable?.engineerId ?? busiestRoute?.engineer_id ?? scenario.engineers[0]?.id ?? ''
}

function openWindowStarts(clock: number): string[] {
  return WINDOW_STARTS.filter((start) => minutes(start) + WINDOW_LENGTH_MIN > clock)
}

function cancellableOrderIds(plan: Plan, clock: number): string[] {
  return plan.routes
    .flatMap((route) => route.stops)
    .filter((stop) => !stop.locked && departureMin(stop) > clock)
    .map((stop) => stop.order_id)
    .sort()
}

export function newOrderLocation(prefix: string, scenario: Scenario, anchor: string, picked: LatLon | null) {
  const base = scenario.orders.find((order) => order.id === anchor)
  let n = 100
  while (scenario.orders.some((order) => order.id === `${prefix}-${n}`)) n += 1
  const lat = picked ? picked[0] : base?.lat ?? null
  const lon = picked ? picked[1] : base?.lon ?? null
  return {
    id: `${prefix}-${n}`,
    address: picked ? tr('ui.day.form.point', { lat: lat!.toFixed(5), lon: lon!.toFixed(5) }) : base?.address ?? '',
    district: picked ? '' : base?.district ?? '',
    lat,
    lon,
    geocode_quality: 'manual',
  }
}

export function emergencyEvent(time: string, location: ReturnType<typeof newOrderLocation>, emergency: WorkType, duration: number): PlanEvent {
  return {
    type: 'urgent_order',
    time,
    order: {
      ...location,
      skill: emergency.skill,
      work_type: emergency.work_type,
      description: tr('ui.day.form.emergency'),
      duration_min: duration,
      window_start: time,
      window_end: '23:59',
      priority: 'urgent',
      priority_tier: emergency.priority_tier,
    },
  }
}

interface SimulationEventFormProps {
  kind: EventKind
  plan: Plan
  scenario: Scenario
  clock: number
  states: EngineerState[]
  picked: LatLon | null
  busy: boolean
  onCancel: () => void
  onAdd: (event: PlanEvent) => void
}

export function SimulationEventForm({
  kind,
  plan,
  scenario,
  clock,
  states,
  picked,
  busy,
  onCancel,
  onAdd,
}: SimulationEventFormProps) {
  const t = useT()
  const time = hhmm(Math.floor(clock))
  const [engineerId, setEngineerId] = useState(() => initialEngineerId(plan, scenario, states, clock))
  const [delay, setDelay] = useState(30)
  const [anchor, setAnchor] = useState(scenario.orders[0]?.id ?? '')
  const [duration, setDuration] = useState<number | null>(null)
  const [workTypes, setWorkTypes] = useState<WorkType[]>([])
  const [workTypesError, setWorkTypesError] = useState<string | null>(null)
  const [workType, setWorkType] = useState('')
  const emergency = workTypes.find((item) => item.priority === 'urgent')
  const regular = workTypes.filter((item) => item.priority === 'normal')
  const chosen = regular.find((item) => item.work_type === workType) ?? regular[0]
  const emergencyDuration = duration ?? emergency?.duration_min
  const windows = openWindowStarts(clock)
  const [windowStart, setWindowStart] = useState(windows[windows.length > 1 ? 1 : 0] ?? '')
  const windowFrom = windows.includes(windowStart) ? windowStart : windows[0]

  useEffect(() => {
    if (kind !== 'new_order' && kind !== 'urgent_order') {
      return
    }
    let cancelled = false
    api
      .workTypes()
      .then((items) => !cancelled && setWorkTypes(items))
      .catch((e) => !cancelled && setWorkTypesError((e as Error).message))
    return () => {
      cancelled = true
    }
  }, [kind])
  const cancellable = cancellableOrderIds(plan, clock)
  const [cancelId, setCancelId] = useState(cancellable[0] ?? '')
  const cancelTarget = cancellable.includes(cancelId) ? cancelId : cancellable[0]

  function submit() {
    if (kind === 'urgent_order') {
      if (!emergency || !emergencyDuration) {
        return
      }
      onAdd(emergencyEvent(time, newOrderLocation('SOS', scenario, anchor, picked), emergency, emergencyDuration))
    } else if (kind === 'new_order') {
      if (!chosen || !windowFrom) {
        return
      }
      onAdd({
        type: 'new_order',
        time,
        order: {
          ...newOrderLocation('NEW', scenario, anchor, picked),
          skill: chosen.skill,
          work_type: chosen.work_type,
          description: chosen.normative,
          duration_min: chosen.duration_min,
          window_start: windowFrom,
          window_end: hhmm(minutes(windowFrom) + WINDOW_LENGTH_MIN),
          priority: 'normal',
          priority_tier: chosen.priority_tier,
        },
      })
    } else if (kind === 'cancel_order') {
      if (cancelTarget) {
        onAdd({ type: 'cancel_order', time, order_id: cancelTarget })
      }
    } else if (kind === 'engineer_unavailable') {
      onAdd({ type: 'engineer_unavailable', time, engineer_id: engineerId })
    } else {
      onAdd({ type: 'engineer_delayed', time, engineer_id: engineerId, minutes: delay })
    }
  }

  const engineerSelect = (
    <label className="field">
      <span className="field-label">{t('ui.day.form.engineer')}</span>
      <select value={engineerId} onChange={(e) => setEngineerId(e.target.value)}>
        {scenario.engineers.map((engineer) => {
          const n = plan.routes.find((r) => r.engineer_id === engineer.id)?.stops.length ?? 0
          return (
            <option key={engineer.id} value={engineer.id}>
              {t('ui.day.form.engineer-visits', { name: engineer.name, count: n })}
            </option>
          )
        })}
      </select>
    </label>
  )

  return (
    <div className="ev-form">
      {(kind === 'urgent_order' || kind === 'new_order') && (
        <>
          <label className="field">
            <span className="field-label">{picked ? t('ui.day.form.address-picked') : t('ui.day.form.address')}</span>
            {picked ? (
              <div className="picked">
                {picked[0].toFixed(5)}, {picked[1].toFixed(5)}
              </div>
            ) : (
              <select value={anchor} onChange={(e) => setAnchor(e.target.value)}>
                {scenario.orders.map((order) => (
                  <option key={order.id} value={order.id}>
                    {order.district ? `${order.district}, ` : ''}
                    {displayAddress(order.address)}
                  </option>
                ))}
              </select>
            )}
            <span className="small muted">{t('ui.day.form.pick')}</span>
          </label>
          {kind === 'urgent_order' && (
            <label className="field">
              <span className="field-label">{t('ui.day.form.duration')}</span>
              <input type="number" min={10} max={480} value={emergencyDuration ?? ''} disabled={!emergency} onChange={(e) => setDuration(Number(e.target.value))} />
              {emergency && <span className="small muted">{t('ui.day.form.normative', { minutes: emergency.duration_min })}</span>}
            </label>
          )}
          {kind === 'urgent_order' && workTypesError && <div className="note bad">{t('ui.day.form.types-failed', { reason: workTypesError })}</div>}
        </>
      )}
      {kind === 'new_order' && (
        <>
          <label className="field">
            <span className="field-label">{t('ui.day.form.work-type')}</span>
            <select value={chosen?.work_type ?? ''} onChange={(e) => setWorkType(e.target.value)}>
              {!regular.length && <option value="">{workTypesError ? t('ui.day.form.types-missing') : t('ui.day.form.loading')}</option>}
              {regular.map((item) => (
                <option key={item.work_type} value={item.work_type}>
                  {t('ui.day.form.work-type-option', { name: item.work_type, minutes: item.duration_min })}
                </option>
              ))}
            </select>
          </label>
          {workTypesError && <div className="note bad">{t('ui.day.form.types-failed', { reason: workTypesError })}</div>}
          <label className="field">
            <span className="field-label">{t('ui.day.form.window')}</span>
            <select value={windowFrom ?? ''} onChange={(e) => setWindowStart(e.target.value)}>
              {!windows.length && <option value="">{t('ui.day.form.windows-closed')}</option>}
              {windows.map((start) => (
                <option key={start} value={start}>
                  {t('ui.day.form.window-option', { from: start, to: hhmm(minutes(start) + WINDOW_LENGTH_MIN) })}
                </option>
              ))}
            </select>
          </label>
        </>
      )}
      {kind === 'cancel_order' && (
        <label className="field">
          <span className="field-label">{t('ui.day.form.order')}</span>
          <select value={cancelTarget ?? ''} onChange={(e) => setCancelId(e.target.value)}>
            {!cancellable.length && <option value="">{t('ui.day.form.all-started')}</option>}
            {cancellable.map((id) => (
              <option key={id} value={id}>
                {id}
              </option>
            ))}
          </select>
        </label>
      )}
      {(kind === 'engineer_unavailable' || kind === 'engineer_delayed') && engineerSelect}
      {kind === 'engineer_delayed' && (
        <div className="seg" role="radiogroup" aria-label={t('ui.day.form.delay')}>
          {[15, 30, 45, 60, 90].map((m) => (
            <button key={m} type="button" role="radio" aria-checked={delay === m} className={delay === m ? 'on' : ''} onClick={() => setDelay(m)}>
              {t('ui.day.form.minutes', { minutes: m })}
            </button>
          ))}
        </div>
      )}
      <div className="ev-form-actions">
        <button type="button" className="primary" disabled={busy || (kind === 'cancel_order' && !cancelTarget) || (kind === 'new_order' && (!chosen || !windowFrom)) || (kind === 'urgent_order' && (!emergency || !emergencyDuration))} onClick={submit}>
          {t('ui.day.form.add')}
        </button>
        <button type="button" className="ghost" onClick={onCancel}>
          {t('ui.common.cancel')}
        </button>
      </div>
    </div>
  )
}
