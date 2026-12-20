import { useState } from 'react'

import type { DomainManifest } from '../domain'
import type { PlanEvent, Scenario, Plan } from '../types'

type Kind = 'job_added' | 'job_cancelled' | 'worker_unavailable'

const FALLBACK: Record<Kind, string> = {
  job_added: 'Новое задание',
  job_cancelled: 'Отмена задания',
  worker_unavailable: 'Исполнитель недоступен',
}

interface Props {
  manifest: DomainManifest | null
  scenario: Scenario
  plan: Plan
  pickedPoint: { lat: number; lon: number } | null
  busy: boolean
  onApply: (event: PlanEvent) => void
}

/** Форма события для диспетчера: одно из трёх, как требует ТЗ §2.1.6.

    Что именно подставляется в новое задание — навык, тип работ, срочность —
    знает предметная область: интерфейс берёт это из её манифеста. */
export function EventPanel({ manifest, scenario, plan, busy, onApply }: Props) {
  const [kind, setKind] = useState<Kind>('job_added')
  const [time, setTime] = useState('12:30')

  const forms = manifest?.ui.event_forms ?? {}
  const words = manifest?.vocabulary
  const title = (key: Kind) => forms[key]?.title ?? FALLBACK[key]
  const addForm = forms.job_added
  const defaults = (addForm?.defaults ?? {}) as Record<string, unknown>

  // Новое задание: адрес берём у существующего, остальное — из манифеста.
  const [anchor, setAnchor] = useState(scenario.jobs[0]?.id ?? '')
  const [extra, setExtra] = useState<Record<string, unknown>>({})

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
          ...defaults,
          ...extra,
          id,
          address: `${base.address} (${title('job_added').toLowerCase()})`,
          district: base.district,
          lat: base.lat,
          lon: base.lon,
          window_start: time,
        } as never,
      })
    } else if (kind === 'job_cancelled') {
      onApply({
        type: 'job_cancelled',
        time,
        job_id: cancelId || cancellable[0],
      })
    } else {
      onApply({ type: 'worker_unavailable', time, worker_id: workerId })
    }
  }

  return (
    <div className="panel">
      <h2>Событие в течение дня</h2>
      <div className="row" style={{ gap: 4, marginBottom: 10, flexWrap: 'wrap' }}>
        {(Object.keys(FALLBACK) as Kind[]).map((key) => (
          <button
            key={key}
            className={kind === key ? 'primary' : ''}
            style={{ fontSize: 12, padding: '4px 8px' }}
            onClick={() => setKind(key)}
          >
            {title(key)}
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
            <label>Адрес (берём у существующего {words?.job.gen ?? 'задания'})</label>
            <select value={anchor} onChange={(e) => setAnchor(e.target.value)}>
              {scenario.jobs.slice(0, 200).map((job) => (
                <option key={job.id} value={job.id}>
                  {job.district}, {job.address}
                </option>
              ))}
            </select>
          </div>
          {(addForm?.fields ?? []).map((field) => (
            <div className="field" key={field.key}>
              <label>{field.title}</label>
              {field.kind === 'enum' && field.enum ? (
                <select
                  value={String(extra[field.key] ?? defaults[field.key] ?? '')}
                  onChange={(e) =>
                    setExtra((current) => ({
                      ...current,
                      [field.key]: e.target.value,
                    }))
                  }
                >
                  {Object.entries(manifest?.ui.enums[field.enum] ?? {}).map(([code, text]) => (
                    <option key={code} value={code}>
                      {text}
                    </option>
                  ))}
                </select>
              ) : (
                <input
                  type={field.kind === 'minutes' ? 'number' : 'text'}
                  value={String(extra[field.key] ?? defaults[field.key] ?? '')}
                  onChange={(e) =>
                    setExtra((current) => ({
                      ...current,
                      [field.key]:
                        field.kind === 'minutes' ? Number(e.target.value) : e.target.value,
                    }))
                  }
                />
              )}
            </div>
          ))}
        </>
      )}

      {kind === 'job_cancelled' && (
        <div className="field">
          <label>Что отменяем</label>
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

      <button
        className="primary"
        style={{ width: '100%' }}
        disabled={busy || !ready}
        onClick={apply}
      >
        {busy ? 'Перестраиваем…' : 'Перестроить план'}
      </button>
      <p className="small muted" style={{ marginBottom: 0 }}>
        Визиты, начатые до времени события, останутся неизменными.
      </p>
    </div>
  )
}
