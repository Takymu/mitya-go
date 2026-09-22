import { useState } from 'react'

import type { PlanEvent, Scenario, Plan } from '../types'

type Kind = 'job_added' | 'job_cancelled' | 'worker_unavailable'

const TITLE: Record<Kind, string> = {
  job_added: 'Срочная заявка',
  job_cancelled: 'Отмена заявки',
  worker_unavailable: 'Инженер недоступен',
}

interface Props {
  scenario: Scenario
  plan: Plan
  pickedPoint: { lat: number; lon: number } | null
  busy: boolean
  onApply: (event: PlanEvent) => void
}

/** Форма события для диспетчера: одно из трёх, как требует ТЗ §2.1.6. */
export function EventPanel({ scenario, plan, busy, onApply }: Props) {
  const [kind, setKind] = useState<Kind>('job_added')
  const [time, setTime] = useState('12:30')

  // Срочная заявка
  const [anchor, setAnchor] = useState(scenario.jobs[0]?.id ?? '')
  const [duration, setDuration] = useState(80)

  // Отмена: только те, что ещё не начаты к моменту события
  const cancellable = plan.routes
    .flatMap((route) => route.stops)
    .filter((stop) => stop.arrival > time)
    .map((stop) => stop.job_id)
  const [cancelId, setCancelId] = useState('')

  const busiest = [...plan.routes].sort((a, b) => b.stops.length - a.stops.length)[0]
  const [workerId, setEngineerId] = useState(busiest?.worker_id ?? '')

  const ready =
    kind === 'job_added'
      ? Boolean(anchor)
      : kind === 'job_cancelled'
        ? Boolean(cancelId || cancellable[0])
        : Boolean(workerId)

  function apply() {
    if (kind === 'job_added') {
      const base = scenario.jobs.find((o) => o.id === anchor)
      if (!base) return
      const id = `SOS-${Math.floor(Math.random() * 900 + 100)}`
      onApply({
        type: 'job_added',
        time,
        job: {
          id,
          address: `${base.address} (авария)`,
          district: base.district,
          lat: base.lat,
          lon: base.lon,
          skill: 'emergency',
          work_type: 'Глобальная проблема',
          description: 'Авария',
          service_min: duration,
          window_start: time,
          window_end: '23:59',
          priority: 'urgent',
        } as never,
      })
    } else if (kind === 'job_cancelled') {
      onApply({ type: 'job_cancelled', time, job_id: cancelId || cancellable[0] })
    } else {
      onApply({ type: 'worker_unavailable', time, worker_id: workerId })
    }
  }

  return (
    <div className="panel">
      <h2>Событие в течение дня</h2>
      <div className="row" style={{ gap: 4, marginBottom: 10, flexWrap: 'wrap' }}>
        {(Object.keys(TITLE) as Kind[]).map((key) => (
          <button
            key={key}
            className={kind === key ? 'primary' : ''}
            style={{ fontSize: 12, padding: '4px 8px' }}
            onClick={() => setKind(key)}
          >
            {TITLE[key]}
          </button>
        ))}
      </div>

      <div className="field">
        <label>Время события</label>
        <input type="time" value={time} onChange={(e) => setTime(e.target.value)} />
      </div>

      {kind === 'job_added' && (
        <>
          <div className="field">
            <label>Адрес (берём у существующей заявки)</label>
            <select value={anchor} onChange={(e) => setAnchor(e.target.value)}>
              {scenario.jobs.slice(0, 200).map((job) => (
                <option key={job.id} value={job.id}>
                  {job.district}, {job.address}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label>Длительность, мин (норматив аварии — 80)</label>
            <input
              type="number"
              min={10}
              max={480}
              value={duration}
              onChange={(e) => setDuration(Number(e.target.value))}
            />
          </div>
        </>
      )}

      {kind === 'job_cancelled' && (
        <div className="field">
          <label>Какую заявку отменяем</label>
          <select value={cancelId} onChange={(e) => setCancelId(e.target.value)}>
            <option value="">— ближайшая подходящая —</option>
            {cancellable.map((id) => (
              <option key={id} value={id}>
                {id}
              </option>
            ))}
          </select>
          {!cancellable.length && (
            <div className="small muted">
              К этому времени все визиты уже начаты — отменять нечего.
            </div>
          )}
        </div>
      )}

      {kind === 'worker_unavailable' && (
        <div className="field">
          <label>Кто выбывает</label>
          <select value={workerId} onChange={(e) => setEngineerId(e.target.value)}>
            {scenario.workers.map((worker) => {
              const route = plan.routes.find((r) => r.worker_id === worker.id)
              return (
                <option key={worker.id} value={worker.id}>
                  {worker.name} ({route?.stops.length ?? 0} визитов)
                </option>
              )
            })}
          </select>
        </div>
      )}

      <button className="primary" style={{ width: '100%' }} disabled={busy || !ready} onClick={apply}>
        {busy ? 'Перестраиваем…' : 'Перестроить план'}
      </button>
      <p className="small muted" style={{ marginBottom: 0 }}>
        Визиты, начатые до времени события, останутся неизменными.
      </p>
    </div>
  )
}
