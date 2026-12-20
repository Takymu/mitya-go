import { useEffect, useState } from 'react'

import { api } from '../api'
import { workerColor, formatMinutes } from '../colors'
import type {
  ControlReference,
  Diff,
  MetricRow,
  JobExplanation,
  Plan,
  Scenario,
} from '../types'
import type { DomainManifest, FieldSpec } from '../domain'
import { capitalize, fieldText, jobSummary } from '../domain'

/* ------------------------------------------------------------ маршруты */

export function RoutesTable({
  manifest,
  scenario,
  plan,
  selectedOrder,
  selectedEngineer,
  onSelectOrder,
  onSelectEngineer,
}: {
  manifest: DomainManifest | null
  scenario: Scenario
  plan: Plan
  selectedOrder: string | null
  selectedEngineer: string | null
  onSelectOrder: (id: string) => void
  onSelectEngineer: (id: string | null) => void
}) {
  const workerIds = scenario.workers.map((e) => e.id)
  const jobsById = Object.fromEntries(scenario.jobs.map((o) => [o.id, o]))
  const routes = plan.routes.filter((r) => r.stops.length)

  if (!routes.length) return <p className="muted" style={{ padding: 12 }}>Маршрутов нет.</p>

  return (
    <div>
      {routes
        .filter((r) => selectedEngineer === null || r.worker_id === selectedEngineer)
        .map((route) => {
          const worker = scenario.workers.find((e) => e.id === route.worker_id)!
          const color = workerColor(workerIds, route.worker_id)
          return (
            <div key={route.worker_id} style={{ marginBottom: 6 }}>
              <div
                className="panel"
                style={{ padding: '8px 12px', cursor: 'pointer', borderLeft: `4px solid ${color}` }}
                onClick={() =>
                  onSelectEngineer(selectedEngineer === route.worker_id ? null : route.worker_id)
                }
              >
                <b>{worker.name}</b>{' '}
                <span className="muted small">
                  {(manifest?.ui.worker_fields ?? [])
                    .map((field: FieldSpec) => fieldText(manifest, worker, field))
                    .filter(Boolean)
                    .join(' · ')}{' '}
                  · {worker.available_from}–{worker.available_to}
                </span>
                <div className="small muted mono">
                  {route.stops.length} визитов · {route.distance_km.toFixed(1)} км ·{' '}
                  {formatMinutes(route.travel_min)} в пути · до {route.end_time}
                </div>
              </div>
              <table>
                <tbody>
                  {route.stops.map((stop) => {
                    const job = jobsById[stop.job_id]
                    return (
                      <tr
                        key={stop.job_id}
                        className={`clickable${selectedOrder === stop.job_id ? ' selected' : ''}`}
                        onClick={() => onSelectOrder(stop.job_id)}
                      >
                        <td className="mono muted" style={{ width: 22 }}>
                          {stop.seq}
                        </td>
                        <td className="mono" style={{ width: 92 }}>
                          {stop.start}–{stop.finish}
                          {stop.locked && (
                            <div className="small muted" title="Выполнено до события">
                              зафиксир.
                            </div>
                          )}
                          {stop.late_min > 0 && (
                            <div
                              className="small"
                              style={{ color: 'var(--bad)' }}
                              title="Время сдвинуто относительно обещанного клиенту — нужен звонок службы поддержки"
                            >
                              +{stop.late_min} мин
                            </div>
                          )}
                        </td>
                        <td>
                          <span className="mono">{job?.id}</span>{' '}
                          {job?.priority === 'urgent' && <span className="badge urgent">срочная</span>}
                          <div className="small muted">
                            {job?.district}, {job?.address}
                          </div>
                        </td>
                        <td className="mono muted small" style={{ width: 54, textAlign: 'right' }}>
                          {stop.travel_km.toFixed(1)} км
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          )
        })}
    </div>
  )
}

/* ------------------------------------------------------- неназначенные */

// Короткие подписи общих причин. Для причин предметной области (кто не подошёл,
// какого ресурса не хватило) подпись приходит с сервера в поле title.
const REASON_TITLE: Record<string, string> = {
  AVAILABILITY: 'окно вне смен',
  UNREACHABLE: 'слишком далеко',
  NO_SLOT: 'не хватило мощности',
  NO_COORDS: 'нет координат',
  MANUAL: 'снята вручную',
}

export function UnassignedList({
  manifest,
  scenario,
  plan,
  selectedOrder,
  onSelectOrder,
}: {
  manifest: DomainManifest | null
  scenario: Scenario
  plan: Plan
  selectedOrder: string | null
  onSelectOrder: (id: string) => void
}) {
  const jobsById = Object.fromEntries(scenario.jobs.map((o) => [o.id, o]))
  if (!plan.unassigned.length) {
    return (
      <p className="muted" style={{ padding: 12 }}>
        Все {manifest?.vocabulary.job.nom_pl ?? 'задания'} распределены.
      </p>
    )
  }
  return (
    <table>
      <thead>
        <tr>
          <th>{capitalize(manifest?.vocabulary.job.nom ?? 'задание')}</th>
          <th>Причина</th>
        </tr>
      </thead>
      <tbody>
        {plan.unassigned.map((item) => {
          const job = jobsById[item.job_id]
          return (
            <tr
              key={item.job_id}
              className={`clickable${selectedOrder === item.job_id ? ' selected' : ''}`}
              onClick={() => onSelectOrder(item.job_id)}
            >
              <td style={{ width: 130 }}>
                <span className="mono">{item.job_id}</span>
                <div className="small muted">
                  {job && `${jobSummary(manifest, job)}, ${job.window_start}–${job.window_end}`}
                </div>
              </td>
              <td>
                <span className="badge">
                  {REASON_TITLE[item.reason_code] ?? (item.title || item.reason_code)}
                </span>
                <div className="small">{item.reason}</div>
              </td>
            </tr>
          )
        })}
      </tbody>
    </table>
  )
}

/* ---------------------------------------------------------- метрики */

export function MetricsPanel({
  manifest,
  plan,
  comparison,
  control,
}: {
  manifest: DomainManifest | null
  plan: Plan
  comparison: MetricRow[]
  control: ControlReference | null
}) {
  const m = plan.metrics
  return (
    <div style={{ padding: 12 }}>
      <div className="stat-grid" style={{ marginBottom: 12 }}>
        <div className="stat">
          <div className="value">
            {m.assigned}
            <span className="muted" style={{ fontSize: 14 }}>
              /{m.jobs_total}
            </span>
          </div>
          <div className="label">назначено {manifest?.vocabulary.job.gen_pl ?? 'заданий'}</div>
        </div>
        <div className="stat">
          <div className="value">
            {m.workers_used}
            <span className="muted" style={{ fontSize: 14 }}>
              /{m.workers_total}
            </span>
          </div>
          <div className="label">
            задействовано {manifest?.vocabulary.worker.gen_pl ?? 'исполнителей'}
          </div>
        </div>
        <div className="stat">
          <div className="value">{m.distance_total_km.toFixed(0)}</div>
          <div className="label">пробег, км</div>
        </div>
        <div className="stat">
          <div className="value">{m.distance_per_job_km.toFixed(1)}</div>
          <div className="label">км на {manifest?.vocabulary.job.acc ?? 'задание'}</div>
        </div>
      </div>

      {m.rescheduled > 0 && (
        <p className="small" style={{ color: 'var(--bad)', marginTop: -6 }}>
          Перенесено за пределы обещанного окна: {m.rescheduled}. Службе поддержки
          нужно предупредить клиентов.
        </p>
      )}

      <h2 style={{ fontSize: 12, color: 'var(--muted)' }}>Сравнение с базовым вариантом</h2>
      <p className="small muted" style={{ marginTop: -4 }}>
        Базовый вариант: {manifest?.vocabulary.job.nom_pl ?? 'задания'} в порядке
        поступления — первому подходящему {manifest?.vocabulary.worker.dat ?? 'исполнителю'},
        без оптимизации.
      </p>
      <table>
        <thead>
          <tr>
            <th>Показатель</th>
            <th style={{ textAlign: 'right' }}>Наш</th>
            <th style={{ textAlign: 'right' }}>Базовый</th>
            <th style={{ textAlign: 'right' }}>Δ</th>
          </tr>
        </thead>
        <tbody>
          {comparison.map((row, index) => (
            <tr key={row.key}>
              <td>
                {row.title}
                {index < 2 && manifest?.ui.metric_badge && (
                  <span
                    className="badge"
                    style={{ marginLeft: 6 }}
                    title={manifest.ui.metric_badge.hint}
                  >
                    {manifest.ui.metric_badge.text}
                  </span>
                )}
              </td>
              <td className="mono" style={{ textAlign: 'right' }}>
                {row.ours.toFixed(row.key.includes('km') ? 1 : 0)}
              </td>
              <td className="mono muted" style={{ textAlign: 'right' }}>
                {row.baseline.toFixed(row.key.includes('km') ? 1 : 0)}
              </td>
              <td
                className={`mono delta ${row.better === null ? '' : row.better ? 'good' : 'bad'}`}
                style={{ textAlign: 'right' }}
              >
                {row.delta > 0 ? '+' : ''}
                {row.delta.toFixed(row.key.includes('km') ? 1 : 0)}
              </td>
            </tr>
          ))}
        </tbody>
      </table>

      {control?.available && (
        <>
          <h2 style={{ fontSize: 12, color: 'var(--muted)', marginTop: 16 }}>
            Справочно: как распределили вручную
          </h2>
          <p className="small muted" style={{ marginTop: -4 }}>
            Контрольный файл выгрузки — не эталон, а факт того же дня. В расчётах
            не используется.
          </p>
          <table>
            <thead>
              <tr>
                <th>Показатель</th>
                <th style={{ textAlign: 'right' }}>Наш</th>
                <th style={{ textAlign: 'right' }}>Факт</th>
              </tr>
            </thead>
            <tbody>
              {control.rows.map((row) => (
                <tr key={row.title}>
                  <td>{row.title}</td>
                  <td className="mono" style={{ textAlign: 'right' }}>
                    {row.ours.toFixed(1)}
                  </td>
                  <td className="mono muted" style={{ textAlign: 'right' }}>
                    {row.control.toFixed(1)}
                  </td>
                </tr>
              ))}
              {control.late_starts > 0 && (
                <tr>
                  <td>Визитов начато позже окна</td>
                  <td className="mono delta good" style={{ textAlign: 'right' }}>
                    0
                  </td>
                  <td className="mono delta bad" style={{ textAlign: 'right' }}>
                    {control.late_starts}
                  </td>
                </tr>
              )}
            </tbody>
          </table>
          <p className="small" style={{ marginTop: 6 }}>
            {control.summary}
          </p>
        </>
      )}

      <h2 style={{ fontSize: 12, color: 'var(--muted)', marginTop: 16 }}>
        Пробег по {manifest?.vocabulary.worker.dat_pl ?? 'исполнителям'}
      </h2>
      <table>
        <tbody>
          {Object.entries(m.distance_by_worker)
            .sort((a, b) => b[1] - a[1])
            .map(([id, km]) => (
              <tr key={id}>
                <td>{id}</td>
                <td className="mono" style={{ textAlign: 'right', width: 70 }}>
                  {km.toFixed(1)} км
                </td>
                <td className="mono muted" style={{ textAlign: 'right', width: 60 }}>
                  {Math.round((m.utilization_by_worker[id] ?? 0) * 100)}%
                </td>
              </tr>
            ))}
        </tbody>
      </table>
    </div>
  )
}

/* ------------------------------------------------------------- diff */

export function DiffView({
  manifest,
  diff,
  scenario,
}: {
  manifest: DomainManifest | null
  diff: Diff | null
  scenario: Scenario
}) {
  if (!diff) {
    return (
      <p className="muted" style={{ padding: 12 }}>
        Событий ещё не было. Здесь появится список изменений после события: нового{' '}
        {manifest?.vocabulary.job.gen ?? 'задания'}, отмены или недоступности{' '}
        {manifest?.vocabulary.worker.gen ?? 'исполнителя'}.
      </p>
    )
  }
  const name = (id: string | null) =>
    scenario.workers.find((e) => e.id === id)?.name ?? id ?? '—'

  return (
    <div>
      <div className="summary">{diff.summary}</div>
      <div style={{ padding: '0 12px 12px' }}>
        <div className="small muted" style={{ marginBottom: 8 }}>
          Зафиксировано визитов, начатых до события: {diff.locked_stops}
        </div>
        {diff.changed.length > 0 && (
          <>
            <h2 style={{ fontSize: 12, color: 'var(--muted)' }}>Изменённые назначения</h2>
            <table>
              <thead>
                <tr>
                  <th>{capitalize(manifest?.vocabulary.job.nom ?? 'задание')}</th>
                  <th>Было</th>
                  <th>Стало</th>
                </tr>
              </thead>
              <tbody>
                {diff.changed.map((change) => (
                  <tr key={change.job_id}>
                    <td className="mono">{change.job_id}</td>
                    <td className="small">
                      {name(change.from_worker)}
                      <div className="mono muted">{change.from_start}</div>
                    </td>
                    <td className="small">
                      {name(change.to_worker)}
                      <div className="mono muted">{change.to_start}</div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </>
        )}
        {[
          ['Добавлены', diff.added],
          ['Удалены', diff.removed],
          ['Удалось разместить', diff.newly_assigned],
          ['Выпали из плана', diff.newly_unassigned],
        ]
          .filter(([, list]) => (list as string[]).length)
          .map(([title, list]) => (
            <p key={title as string} className="small">
              <b>{title as string}:</b> <span className="mono">{(list as string[]).join(', ')}</span>
            </p>
          ))}
      </div>
    </div>
  )
}

/* ---------------------------------------------------- карточка задания */

export function JobCard({
  manifest,
  planId,
  scenario,
  jobId,
  onClose,
  onManual,
}: {
  manifest: DomainManifest | null
  planId: string
  scenario: Scenario
  jobId: string
  onClose: () => void
  onManual: (jobId: string, workerId: string | null) => void
}) {
  const [card, setCard] = useState<
    (JobExplanation & { assigned: boolean; reason?: string; reason_code?: string; title?: string }) | null
  >(null)
  const [error, setError] = useState<string | null>(null)
  const job = scenario.jobs.find((o) => o.id === jobId)

  useEffect(() => {
    setCard(null)
    setError(null)
    api
      .explain(planId, jobId)
      .then(setCard)
      .catch((e) => setError(e.message))
  }, [planId, jobId])

  if (!job) return null

  return (
    <div className="card">
      <div className="row">
        <h3 className="grow">
          {job.id}
        </h3>
        <button onClick={onClose}>×</button>
      </div>
      <div className="small muted" style={{ marginBottom: 8 }}>
        {jobSummary(manifest, job)}
        <br />
        {job.service_min} мин · окно {job.window_start}–{job.window_end}
        <br />
        {job.district}, {job.address}
      </div>

      {error && <div className="error">{error}</div>}
      {!card && !error && (
        <div className="muted small">
          <span className="spinner" />
          загружаем объяснение…
        </div>
      )}

      {card?.assigned && (
        <>
          <b className="small">{card.headline}</b>
          <ul>
            {card.checks.map((check, i) => (
              <li key={i} className={check.ok ? 'check-ok' : 'check-bad'}>
                {check.text}
              </li>
            ))}
          </ul>
          <div className="small muted">{card.travel}</div>
          {card.alternatives.length > 0 && (
            <>
              <div className="small" style={{ marginTop: 8, fontWeight: 600 }}>
                Альтернативы
              </div>
              <ul className="small">
                {card.alternatives.map((text, i) => (
                  <li key={i}>{text}</li>
                ))}
              </ul>
            </>
          )}
          <div className="small" style={{ marginTop: 6 }}>
            {card.why}
          </div>
        </>
      )}

      {card && !card.assigned && (
        <>
          <span className="badge">
            {REASON_TITLE[card.reason_code ?? ''] ?? (card.title || 'не назначена')}
          </span>
          <p className="small">{card.reason}</p>
        </>
      )}

      <div className="row" style={{ marginTop: 10, gap: 6 }}>
        <select
          className="grow"
          defaultValue=""
          onChange={(event) => {
            const value = event.target.value
            if (value) onManual(jobId, value === '__none__' ? null : value)
            event.target.value = ''
          }}
        >
          <option value="">Переназначить вручную…</option>
          <option value="__none__">— снять с маршрута —</option>
          {scenario.workers.map((worker) => (
            <option key={worker.id} value={worker.id}>
              {worker.name} ({manifest?.modes[worker.mode] ?? worker.mode})
            </option>
          ))}
        </select>
      </div>
    </div>
  )
}
