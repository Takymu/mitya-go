import { workerColor, hhmm, minutes } from '../colors'
import type { DomainManifest } from '../domain'
import { jobColor } from '../domain'
import type { Plan, Scenario } from '../types'

interface Props {
  manifest: DomainManifest | null
  scenario: Scenario
  plan: Plan
  selectedOrder: string | null
  selectedEngineer: string | null
  onSelectOrder: (jobId: string) => void
  onSelectEngineer: (workerId: string | null) => void
}

/** Диаграмма занятости исполнителей: работа, дорога и ожидание по часам. */
export function Timeline({
  manifest,
  scenario,
  plan,
  selectedOrder,
  selectedEngineer,
  onSelectOrder,
  onSelectEngineer,
}: Props) {
  const workerIds = scenario.workers.map((e) => e.id)
  const jobsById = Object.fromEntries(scenario.jobs.map((o) => [o.id, o]))

  const from = Math.min(...scenario.workers.map((e) => minutes(e.available_from)), 9 * 60)
  const to = Math.max(...scenario.workers.map((e) => minutes(e.available_to)), 23 * 60)
  const span = Math.max(to - from, 60)
  const percent = (value: number) => ((value - from) / span) * 100

  const eventAt = plan.event ? minutes(plan.event.time) : null
  const hours: number[] = []
  for (let h = Math.ceil(from / 60); h <= Math.floor(to / 60); h += 2) hours.push(h)

  return (
    <div className="timeline">
      {scenario.workers.map((worker) => {
        const route = plan.routes.find((r) => r.worker_id === worker.id)
        const color = workerColor(workerIds, worker.id)
        const dimmed = selectedEngineer !== null && selectedEngineer !== worker.id
        return (
          <div
            className="tl-row"
            key={worker.id}
            style={{ opacity: dimmed ? 0.35 : 1 }}
            title={`${worker.name}, смена ${worker.available_from}–${worker.available_to}`}
          >
            <div
              className="tl-name"
              style={{ cursor: 'pointer', color: route?.stops.length ? color : undefined }}
              onClick={() =>
                onSelectEngineer(selectedEngineer === worker.id ? null : worker.id)
              }
            >
              {/* «Инженер 12» → «№12»: в узкой колонке важен номер, а не должность */}
              {worker.name.replace(/^\S+\s+(\d+)$/, '№$1')}
            </div>
            <div className="tl-track">
              {/* смена как светлая подложка */}
              <div
                className="tl-bar"
                style={{
                  left: `${percent(minutes(worker.available_from))}%`,
                  width: `${((minutes(worker.available_to) - minutes(worker.available_from)) / span) * 100}%`,
                  background: '#e6e9ee',
                }}
              />
              {route?.stops.map((stop) => {
                const job = jobsById[stop.job_id]
                const arrival = minutes(stop.arrival)
                const start = minutes(stop.start)
                const finish = minutes(stop.finish)
                return (
                  <span key={stop.job_id}>
                    <div
                      className="tl-bar travel"
                      style={{
                        left: `${percent(arrival - stop.travel_min)}%`,
                        width: `${(stop.travel_min / span) * 100}%`,
                      }}
                    />
                    {stop.wait_min > 0 && (
                      <div
                        className="tl-bar wait"
                        style={{
                          left: `${percent(arrival)}%`,
                          width: `${(stop.wait_min / span) * 100}%`,
                        }}
                      />
                    )}
                    <div
                      className={`tl-bar work${stop.locked ? ' locked' : ''}`}
                      style={{
                        left: `${percent(start)}%`,
                        width: `${Math.max((finish - start) / span, 0.004) * 100}%`,
                        background: jobColor(manifest, job) ?? color,
                        outline: selectedOrder === stop.job_id ? '2px solid #1d2430' : undefined,
                      }}
                      onClick={() => onSelectOrder(stop.job_id)}
                      title={`${stop.job_id} · ${stop.start}–${stop.finish}${
                        stop.locked ? ' · выполнено до события' : ''
                      }`}
                    />
                  </span>
                )
              })}
              {eventAt !== null && (
                <div className="tl-now" style={{ left: `${percent(eventAt)}%` }} />
              )}
            </div>
          </div>
        )
      })}
      <div className="tl-axis">
        {hours.map((h) => (
          <span key={h}>{hhmm(h * 60)}</span>
        ))}
      </div>
    </div>
  )
}
