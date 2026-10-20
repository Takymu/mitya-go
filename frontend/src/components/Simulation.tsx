import { useMemo, useState, type ReactNode } from 'react'

import { ordersById } from '../derive'
import type { LatLon } from '../geo'
import { routeLegs } from '../geo'
import { useT } from '../i18n/I18nProvider'
import type { Translator } from '../i18n/i18n'
import { engineerState, eventKindTitle, marksFromEvents, STATUS_RU, type EngineerState, type SimStatus, type Simulation, type Speed } from '../sim'
import { hhmm, minutes } from '../time'
import type { EventKind, Order, Plan, PlanGeometry, Scenario } from '../types'
import './Simulation.css'

interface SimulationViewInput {
  sim: Simulation
  plan: Plan | null
  scenario: Scenario | null
  geometry: PlanGeometry | null
  enabled: boolean
}

export interface SimulationView {
  states: EngineerState[]
  byId: Record<string, EngineerState>
  group: Set<string> | null
  unavailable: Set<string>
  statusFilter: EngineerState['status'] | null
  setStatusFilter: (status: EngineerState['status'] | null) => void
  form: EventKind | null
  setForm: (kind: EventKind | null) => void
  picked: LatLon | null
  setPicked: (point: LatLon | null) => void
}

const NO_STATES: EngineerState[] = []

export function useSimulationView({ sim, plan, scenario, geometry, enabled }: SimulationViewInput): SimulationView {
  const [form, setForm] = useState<EventKind | null>(null)
  const [picked, setPicked] = useState<LatLon | null>(null)
  const [statusFilter, setStatusFilter] = useState<EngineerState['status'] | null>(null)
  const active = enabled && plan !== null && scenario !== null
  const orders = useMemo<Record<string, Order>>(() => (scenario ? ordersById(scenario) : {}), [scenario])
  const marks = useMemo(() => marksFromEvents([...(plan?.event_history ?? []), ...sim.events.filter((e) => e.status === 'done').map((e) => e.event)]), [sim.events, plan])
  const legs = useMemo(() => {
    const result: Record<string, LatLon[][]> = {}
    if (!active) {
      return result
    }
    for (const route of plan.routes) result[route.engineer_id] = routeLegs(plan, route.engineer_id, scenario, orders, geometry)
    return result
  }, [active, plan, scenario, orders, geometry])

  const states: EngineerState[] = active
    ? scenario.engineers.map((engineer) =>
        engineerState(
          sim.clock,
          engineer,
          plan.routes.find((r) => r.engineer_id === engineer.id),
          legs[engineer.id] ?? [],
          scenario,
          orders,
          marks[engineer.id],
        ),
      )
    : NO_STATES
  const byId = Object.fromEntries(states.map((s) => [s.engineerId, s]))
  const group = statusFilter ? new Set(states.filter((s) => s.status === statusFilter).map((s) => s.engineerId)) : null
  const unavailable = new Set(
    Object.entries(marks)
      .filter(([, m]) => m.unavailableFrom !== undefined && sim.clock >= m.unavailableFrom)
      .map(([id]) => id),
  )
  return { states, byId, group, unavailable, statusFilter, setStatusFilter, form, setForm, picked, setPicked }
}

interface SimulationBarProps {
  sim: Simulation
  onReset: () => void
  lead?: ReactNode
}

export function SimulationBar({ sim, onReset, lead = null }: SimulationBarProps) {
  const t = useT()
  const restart = t('ui.day.restart')
  const [from, to] = sim.range
  const pct = (t: number) => ((t - from) / (to - from)) * 100
  return (
    <div className="sim-bar">
      {lead}
      <div className="sim-controls">
        <button
          type="button"
          className="primary play"
          onClick={sim.toggle}
          disabled={sim.busy}
          aria-label={sim.playing ? t('ui.day.sim.pause') : t('ui.day.sim.play')}
        >
          {sim.playing ? <PauseGlyph /> : <PlayGlyph />}
          {playLabel(sim, t)}
        </button>
        <div className="sim-clock" aria-live="off">
          {sim.clockLabel}
        </div>
        <div className="seg" role="radiogroup" aria-label={t('ui.day.sim.speed')}>
          {([30, 60, 120] as Speed[]).map((s) => (
            <button key={s} type="button" role="radio" aria-checked={sim.speed === s} className={sim.speed === s ? 'on' : ''} onClick={() => sim.setSpeed(s)}>
              {t('ui.day.sim.speed-option', { speed: s })}
            </button>
          ))}
        </div>
        <div className="scrub">
          <span className="scrub-end" aria-hidden>
            {hhmm(from)}
          </span>
          <div className="scrub-track">
            <div className="scrub-ticks" aria-hidden>
              {sim.events.map((e) => (
                <i
                  key={e.id}
                  className={`tick ${e.status}`}
                  style={{ left: `${pct(minutes(e.event.time))}%` }}
                  title={t('ui.day.sim.tick', { time: e.event.time, kind: eventKindTitle(e.event.type) })}
                />
              ))}
            </div>
            <input
              type="range"
              min={from}
              max={to}
              step={1}
              value={Math.floor(sim.clock)}
              disabled={sim.busy}
              aria-label={t('ui.day.sim.clock')}
              onChange={(e) => sim.setClock(Number(e.target.value))}
            />
          </div>
          <span className="scrub-end" aria-hidden>
            {hhmm(to)}
          </span>
        </div>
        <button type="button" className="ghost restart" onClick={onReset} disabled={sim.busy} aria-label={restart} title={restart}>
          <RestartGlyph />
        </button>
      </div>
    </div>
  )
}

function playLabel(sim: Simulation, t: Translator): string {
  if (sim.resumeIn !== null) {
    return t('ui.day.sim.resume', { seconds: sim.resumeIn })
  }
  return sim.playing ? t('ui.day.sim.pause') : t('ui.day.sim.play')
}

interface StatusLegendProps {
  states?: EngineerState[]
  active: EngineerState['status'] | null
  onPick?: (status: EngineerState['status']) => void
  cursor?: { time: number; counts: [SimStatus, number][] }
}

export function StatusLegend({ states = NO_STATES, active, onPick, cursor }: StatusLegendProps) {
  const t = useT()
  const counts = new Map<string, number>()
  for (const s of states) counts.set(s.status, (counts.get(s.status) ?? 0) + 1)
  const shown = cursor?.counts ?? (Object.keys(STATUS_RU) as EngineerState['status'][])
    .filter((key) => counts.get(key) || key === active)
    .map((key) => [key, counts.get(key) ?? 0] as [SimStatus, number])
  return (
    <div className="status-legend" role={cursor ? 'group' : undefined} aria-label={cursor ? t('ui.time.statuses', { time: cursor.time }) : undefined}>
      {shown.map(([key, count]) => {
        const label = cursor ? t(`ui.time.status.${key}`) : STATUS_RU[key]
        return (
          onPick === undefined ? (
            <span key={key} className={`status s-${key} ${count === 0 ? 'is-zero' : ''}`}>
              {label} {count}
            </span>
          ) : (
            <button
              key={key}
              type="button"
              className={`status s-${key} ${key === active ? 'on' : ''}`}
              aria-pressed={key === active}
              onClick={() => onPick(key)}
            >
              {label} {count}
            </button>
          )
        )
      })}
    </div>
  )
}


function RestartGlyph() {
  return (
    <svg className="glyph" viewBox="0 0 16 16" aria-hidden>
      <path d="M3 8a5 5 0 1 0 1.5-3.6M3 2.5v2.8h2.8" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  )
}

function PlayGlyph() {
  return (
    <svg className="glyph" viewBox="0 0 16 16" aria-hidden>
      <path d="M4.5 2.8v10.4L13 8z" fill="currentColor" />
    </svg>
  )
}
function PauseGlyph() {
  return (
    <svg className="glyph" viewBox="0 0 16 16" aria-hidden>
      <rect x="3.5" y="2.8" width="3" height="10.4" rx="0.8" fill="currentColor" />
      <rect x="9.5" y="2.8" width="3" height="10.4" rx="0.8" fill="currentColor" />
    </svg>
  )
}
